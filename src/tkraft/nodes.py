"""NodeEditor: boxes with input and output ports, joined by curved links. Standard library only.

    graph = NodeGraph([Node("photo", "Photo", outputs=[Port("image", "image")], rows=["beach.png"]),
                       Node("blur", "Blur", inputs=[Port("image", "image")], outputs=[Port("image", "image")], x=260)])
    graph.connect("photo", "image", "blur", "image")
    editor = NodeEditor(parent, graph, menu=lambda x, y: [("Blur", lambda: editor.insert(Node("blur", "Blur"), x, y))])
    editor.on_change = lambda change: not any(node.id == "photo" for node in change.removed)      # False refuses

The parts and what each of them owns:

* ``Port``, ``Node`` and ``Link`` are values that never change. A change puts a new ``Node`` in the place of the old one.
* ``NodeGraph`` owns the nodes and the links and keeps the rules: every port of a link exists, the types fit, an input takes
  one link (``Port(many=True)`` takes more), and links make no loop unless the graph is made with ``cycles=True``. The type
  ``any`` fits everything; ``casts`` lists other pairs that fit. It has no Tk. ``watch(callback)`` tells of every change with
  a ``GraphChange``; the changes inside ``with graph.batch("Load"):`` are told as one, or taken back when an error leaves it.
* ``layered`` works out places from left to right. ``node_size`` and ``port_place`` say how large a node is and where its
  ports are, in the units of the graph: at zoom 1 a unit is one design pixel (more where the default font is large).
* ``NodeEditor`` owns the view (the zoom and the place), the selection, the undo steps and the drag that is going on. It
  watches the graph, so the program changes ``editor.graph`` itself and the picture, the selection and undo follow.

Mouse: click to choose a node or a link, with Control or Shift to add or take away, and drag over an empty place to choose
all nodes that the frame touches. Drag a node to move the selection. Drag from a port to make a link: the ports it may go to are
marked, and the reason shows when one refuses. Drag the end of a link (or the input it goes to) to put it elsewhere, or to an
empty place to remove it. The wheel zooms at the pointer, with Shift it moves the view sideways, and dragging with the middle
button moves the view, as does the small map in the corner. A double click opens a node (``on_open(node)``). The right button
opens a menu; what ``menu`` returns for the place stands first in it.

Keys: the arrows go to the next node in that direction, with Shift they add it, and with Control they move the selection. Home
and End go to the first and last node. L starts a link: Up and Down choose the port, Enter goes on, the arrows choose among
the ports that may take it, Enter links and Escape gives up; Delete at a port removes its links. Delete removes the selection,
Control+C, X, V and D copy, cut, paste and duplicate, Control+A chooses all, Control+Z and Control+Y undo and redo. Plus and
minus zoom, Escape chooses nothing, and with nothing chosen Control and the arrows move the view. 0 shows the actual size, F fits everything in the window, and Insert, the Menu key or Shift+F10 opens the menu.

``on_change(change)`` runs before a change that the user makes; False refuses it. ``insert``, ``paste``, ``duplicate``,
``cut``, ``delete_selection`` and ``arrange`` stand for the user and ask as well. Undo and redo do not ask, and neither does a change that the program makes in the graph.
After every change, whoever made it, the editor generates ``<<GraphChanged>>`` and ``last_change`` holds the ``GraphChange``.
``<<NodeSelected>>`` and ``on_select(nodes)`` follow the selection, and ``variable`` holds the id of the current node.
``state`` is ``normal``, ``readonly`` (look, choose and copy, but change nothing) or ``disabled``.
"""

from __future__ import annotations

import contextlib
import dataclasses
import heapq
import json
import math
import sys
import time
import tkinter as tk
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from . import ctl as ctl
from . import gantt as gantt
from . import look as look
from . import navigation as navigation
from . import paint as paint
from . import press as press
from . import undo as undo

ANY = "any"
TO = " \u2192 "  # between the names of nodes in a message
FAR = 10_000_000  # the largest coordinate
MAX_NODES, MAX_LINKS = 50_000, 200_000  # in a graph: ``from_dict`` reads no more, so none may be made
MAX_PARTS = 64  # ports on a side, and rows of text
MAX_ID, MAX_TEXT, MAX_DATA = 200, 2000, 200
HEAD, SLOT, LINE, EDGE = 28, 22, 18, 5  # heights in a node: the title, a port, a row of text, the space around a group of them
SMALLEST, LARGEST = 0.1, 3.0  # zoom
STEP = 1.25  # of the wheel and the keys
PORTS_FROM, TITLE_FROM, TEXT_FROM = 0.25, 0.3, 0.45  # the zoom from which each of them is drawn: below it they cannot be read
MAP = (160, 110)  # the size of the overview, in design pixels
TILE = 128  # pixels: a smooth link is a row of square pictures
SMOOTH_MS, EDGE_MS, NOTICE_MS = 100, 30, 4000
SLOWEST_EDGE_MS = 1000  # between two steps at the edge on a display that takes long to draw
CLIP, MAX_CLIP = "tkraft-nodes", 50_000_000  # the mark of nodes on the clipboard, and the most characters that are read
ARROWS = {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1)}
Place = tuple[float, float]
Spot = tuple[str, str, str]  # a node, "in" or "out", and the name of a port
State = tuple["dict[str, Node]", "dict[Link, None]"]


# -- values ------------------------------------------------------------------------------------------


def _text(value: Any, name: str, limit: int = MAX_TEXT, empty: bool = True) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be text, not {value!r:.80}")
    if not value and not empty:
        raise ValueError(f"{name} must not be empty")
    if len(value) > limit:
        raise ValueError(f"{name} must have at most {limit} characters, not {len(value)}")
    try:
        value.encode()
    except UnicodeEncodeError:
        raise ValueError(f"{name} holds half a character") from None  # Tk cannot show it and no file can hold it
    return value


def _place(value: Any, name: str) -> float:
    if isinstance(value, int) and not isinstance(value, bool) and abs(value) > FAR:  # it may be too large for a float
        raise ValueError(f"{name} must be from {-FAR} to {FAR}")
    found = ctl.number(value, name)
    if abs(found) > FAR:
        raise ValueError(f"{name} must be from {-FAR} to {FAR}, not {value!r}")
    return value if isinstance(value, int) else found


@dataclass(frozen=True)
class Port:
    """A place on a node where links begin or end. ``type`` decides what fits, ``label`` is shown in place of the name, and
    an input with ``many`` takes more than one link. An output always does."""

    name: str
    type: str = ANY
    label: str = ""
    many: bool = False

    def __post_init__(self) -> None:
        _text(self.name, "the name of a port", MAX_ID, empty=False)
        _text(self.type, "the type of a port", MAX_ID, empty=False)
        _text(self.label, "the label of a port")
        if not isinstance(self.many, bool):
            raise ValueError(f"many must be True or False, not {self.many!r:.80}")


def _listed(value: Any, name: str) -> Sequence[Any]:
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{name} must be a list, not {value!r:.80}")
    if len(value) > MAX_PARTS:
        raise ValueError(f"{name} must have at most {MAX_PARTS} entries, not {len(value)}")
    return value


def _ports(value: Any, name: str) -> tuple[Port, ...]:
    ports = tuple(Port(port) if isinstance(port, str) else port for port in _listed(value, name))
    for port in ports:
        if not isinstance(port, Port):
            raise ValueError(f"{name} must hold Port or text, not {port!r:.80}")
    names = [port.name for port in ports]
    if len(set(names)) < len(names):
        raise ValueError(f"{name} has two ports with one name: {', '.join(names):.200}")
    return ports


def _facts(value: Any) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or len(value) > MAX_DATA:
        raise ValueError(f"data must be a dict of at most {MAX_DATA} entries, not {value!r:.80}")
    for key, item in value.items():
        _text(key, "a key of data", MAX_ID)
        if isinstance(item, str):
            _text(item, f"data[{key!r}]", 100_000)
        elif isinstance(item, float):
            ctl.number(item, f"data[{key!r}]")
        elif item is not None and not isinstance(item, bool) and not (isinstance(item, int) and abs(item) < 2 ** 63):
            raise ValueError(f"data[{key!r}] must be text, a number, True, False or None, not {item!r:.80}")
    return MappingProxyType(dict(value))


@dataclass(frozen=True)
class Node:
    """A box. ``inputs`` and ``outputs`` hold ports (text is a port of the type ``any``), ``rows`` lines of text shown below
    them. ``kind`` and ``data`` (a flat dict of text and numbers) belong to the program; they are saved and copied."""

    id: str
    title: str = ""
    inputs: Sequence[Any] = ()
    outputs: Sequence[Any] = ()
    x: float = 0
    y: float = 0
    rows: Sequence[str] = ()
    kind: str = ""
    width: int = 160
    data: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        def put(name: str, value: Any) -> None:
            object.__setattr__(self, name, value)

        _text(self.id, "id", MAX_ID, empty=False)
        put("title", _text(self.title, "title") or self.id)
        _text(self.kind, "kind", MAX_ID)
        put("inputs", _ports(self.inputs, "inputs"))
        put("outputs", _ports(self.outputs, "outputs"))
        put("rows", tuple(_text(row, "a row") for row in _listed(self.rows, "rows")))
        put("x", _place(self.x, "x"))
        put("y", _place(self.y, "y"))
        ctl.whole(self.width, "width", 60, 2000)
        put("data", _facts(self.data))

    def ports(self, side: str) -> tuple[Port, ...]:
        """The ports of a side, ``in`` or ``out``."""
        return self.inputs if side == "in" else self.outputs  # type: ignore[return-value]

    def port(self, side: str, name: str) -> Port | None:
        return next((port for port in self.ports(side) if port.name == name), None)


@dataclass(frozen=True)
class Link:
    """From the port ``output`` of the node ``source`` to the port ``input`` of the node ``target``."""

    source: str
    output: str
    target: str
    input: str

    def __post_init__(self) -> None:
        for part in dataclasses.fields(self):
            _text(getattr(self, part.name), part.name, MAX_ID, empty=False)

    @property
    def start(self) -> Spot:
        return self.source, "out", self.output

    @property
    def end(self) -> Spot:
        return self.target, "in", self.input


@dataclass(frozen=True)
class GraphChange:
    """What a change does. ``kind`` is ``add``, ``remove``, ``replace``, ``move``, ``link``, ``unlink``, ``relink``, ``paste``,
    ``duplicate``, ``cut``, ``arrange``, ``batch``, ``undo`` or ``redo``; ``changed`` holds pairs of the old and the new node."""

    kind: str
    name: str
    added: tuple[Node, ...] = ()
    removed: tuple[Node, ...] = ()
    changed: tuple[tuple[Node, Node], ...] = ()
    linked: tuple[Link, ...] = ()
    unlinked: tuple[Link, ...] = ()

    @property
    def empty(self) -> bool:
        return not (self.added or self.removed or self.changed or self.linked or self.unlinked)


class LinkError(ValueError):
    """A link that the rules of the graph refuse; the text is the reason."""


# -- the graph ---------------------------------------------------------------------------------------


class NodeGraph:
    """Nodes and the links between them, without Tk. See the module text."""

    def __init__(self, nodes: Iterable[Node] = (), links: Iterable[Link] = (), cycles: bool = False, casts: Iterable[tuple[str, str]] = ()) -> None:
        self.cycles = bool(cycles)
        pairs = [casts] if isinstance(casts, str) else list(casts)
        for pair in pairs:
            if not isinstance(pair, tuple) or len(pair) != 2 or not all(isinstance(name, str) for name in pair):
                raise ValueError(f"casts must hold pairs of types like ('int', 'float'), not {pair!r:.80}")
        self.casts = frozenset(pairs)
        self._nodes: dict[str, Node] = {}
        self._links: dict[Link, None] = {}
        self._at: dict[Spot, dict[Link, None]] = {}  # the links of a port
        self._watchers: list[Callable[[GraphChange], Any]] = []
        self._untold: list[tuple[Callable[[GraphChange], Any], GraphChange]] = []  # what the watchers have still to hear
        self._taken_back: list[Callable[[], Any]] = []  # called when an error has undone a batch, which no watcher hears of
        self._depth = 0  # of batches
        self._numbers: dict[str, int] = {}  # where the search for a free id goes on
        self.revision = 0  # grows with every change
        for node in nodes:
            self.add(node)
        self._load(list(links), lambda index, problem: f"links[{index}]: {problem}")

    def _load(self, links: list[Any], words: Callable[[int, str], str]) -> None:
        """Many links at once: the search for a loop runs one time at the end, not for each of them."""
        for index, link in enumerate(links):
            if not isinstance(link, Link):
                raise ValueError(words(index, f"must be a Link, not {link!r:.80}"))
            reason = self.why_not(link, upstream=frozenset())
            if reason:
                raise LinkError(words(index, reason))
            self._put_link(link)
        loop = [] if self.cycles else self._loop()
        if loop:
            index = next(index for index, link in enumerate(links) if (link.source, link.target) == (loop[0], loop[1]))
            raise LinkError(words(index, f"the links make a loop: {TO.join(loop):.200}"))

    # -- reading

    @property
    def nodes(self) -> list[Node]:
        return list(self._nodes.values())

    @property
    def links(self) -> list[Link]:
        return list(self._links)

    def __len__(self) -> int:
        return len(self._nodes)

    def __contains__(self, key: Any) -> bool:
        return isinstance(key, str) and key in self._nodes

    def node(self, key: str) -> Node:
        """The node with this id; ValueError when there is none."""
        if key not in self:
            raise ValueError(f"there is no node {key!r:.80}")
        return self._nodes[key]

    def links_at(self, spot: Spot) -> list[Link]:
        """The links of one port."""
        return list(self._at.get(spot, ()))

    def _links_of(self, key: str, side: str) -> list[Link]:
        return [link for port in self.node(key).ports(side) for link in self._at.get((key, side, port.name), ())]

    def incoming(self, key: str) -> list[Link]:
        return self._links_of(key, "in")

    def outgoing(self, key: str) -> list[Link]:
        return self._links_of(key, "out")

    # -- the rules

    def fits(self, output: str, input: str) -> bool:
        """Whether a value of the type ``output`` may go into a port of the type ``input``."""
        return output == input or ANY in (output, input) or (output, input) in self.casts

    def upstream(self, key: str, without: Link | None = None) -> set[str]:
        """The node and all that it gets something from, directly or not. A link from it to one of these makes a loop."""
        return self._reach(key, "in", without)

    def downstream(self, key: str, without: Link | None = None) -> set[str]:
        """The node and all that gets something from it. A link to it from one of these makes a loop."""
        return self._reach(key, "out", without)

    def _reach(self, key: str, side: str, without: Link | None) -> set[str]:
        found, todo = {key}, [key]
        while todo:
            for link in self._links_of(todo.pop(), side):
                other = link.source if side == "in" else link.target
                if other not in found and link != without:
                    found.add(other)
                    todo.append(other)
        return found

    def why_not(self, link: Link, without: Link | None = None, upstream: Iterable[str] | None = None) -> str:
        """Why this link cannot be made, or "" when it can. ``without`` is a link that goes when this one comes, and
        ``upstream`` the result of the method of that name for ``link.source``, for a caller that asks many times."""
        for key in (link.source, link.target):
            if key not in self._nodes:
                return f"there is no node {key!r:.80}"
        source, target = self._nodes[link.source], self._nodes[link.target]
        output, taken = source.port("out", link.output), target.port("in", link.input)
        if output is None:
            return f"{source.title:.80} has no output {link.output!r:.80}"
        if taken is None:
            return f"{target.title:.80} has no input {link.input!r:.80}"
        if not self.fits(output.type, taken.type):
            return f"{output.type:.80} does not fit {taken.type:.80}"
        if link in self._links and link != without:
            return "these two are already linked"
        if len(self._links) - (without in self._links) >= MAX_LINKS:
            return f"a graph holds at most {MAX_LINKS} links"
        there = self._at.get(link.end, {})
        if not taken.many and len(there) > (without in there):
            return f"{target.title:.80} takes only one link at {(taken.label or taken.name)!r:.80}"
        if not self.cycles and link.target in (self.upstream(link.source, without) if upstream is None else upstream):
            return "this link would make a loop"
        return ""

    def _after(self) -> dict[str, dict[str, None]]:
        after: dict[str, dict[str, None]] = {key: {} for key in self._nodes}
        for link in self._links:
            after[link.source][link.target] = None
        return after

    def _loop(self) -> list[str]:
        return gantt.find_cycle(self._after())

    def order(self) -> list[Node]:
        """The nodes so that each stands after all it gets something from; ValueError when the links make a loop."""
        after, waits = self._after(), dict.fromkeys(self._nodes, 0)
        for targets in after.values():
            for key in targets:
                waits[key] += 1
        rank = {key: index for index, key in enumerate(self._nodes)}
        names, ready, found = list(self._nodes), [rank[key] for key, count in waits.items() if not count], []
        heapq.heapify(ready)
        while ready:
            key = names[heapq.heappop(ready)]
            found.append(self._nodes[key])
            for target in after[key]:
                waits[target] -= 1
                if not waits[target]:
                    heapq.heappush(ready, rank[target])
        if len(found) < len(names):
            raise ValueError(f"the graph has a loop: {TO.join(self._loop()):.200}")
        return found

    # -- changing

    def _put_link(self, link: Link) -> None:
        self._links[link] = None
        for spot in (link.start, link.end):
            self._at.setdefault(spot, {})[link] = None

    def _drop_link(self, link: Link) -> None:
        del self._links[link]
        for spot in (link.start, link.end):
            del self._at[spot][link]
            if not self._at[spot]:
                del self._at[spot]

    def _tell(self, change: GraphChange) -> None:
        """Call every watcher, also after a fault in one of them; the first error is raised at the end. A watcher may change the
        graph: the others then hear of the change before it first, so that each of them gets all changes in their order."""
        self.revision += 1
        if self._depth:
            return
        self._untold += [(callback, change) for callback in self._watchers]
        first: BaseException | None = None
        while self._untold:
            callback, news = self._untold.pop(0)
            if callback not in self._watchers:  # one before it took it away
                continue
            try:
                callback(news)
            except BaseException as error:  # noqa: BLE001 - raised below
                if first is None:
                    first = error
                else:
                    first.add_note(f"another watcher of the graph failed as well: {error!r}")
        if first is not None:
            raise first

    def add(self, node: Node) -> None:
        if not isinstance(node, Node):
            raise ValueError(f"node must be a Node, not {node!r:.80}")
        if node.id in self._nodes:
            raise ValueError(f"there is already a node {node.id!r:.80}")
        if len(self._nodes) >= MAX_NODES:
            raise ValueError(f"a graph holds at most {MAX_NODES} nodes")
        self._nodes[node.id] = node
        self._tell(GraphChange("add", f"Add {node.title}", added=(node,)))

    def remove(self, key: str) -> None:
        """Take a node out, with its links."""
        node = self.node(key)
        gone = tuple(dict.fromkeys([*self.incoming(key), *self.outgoing(key)]))
        for link in gone:
            self._drop_link(link)
        del self._nodes[key]
        self._tell(GraphChange("remove", f"Delete {node.title}", removed=(node,), unlinked=gone))

    def replace(self, node: Node) -> None:
        """Put ``node`` in the place of the node with its id. Links that no longer fit its ports go."""
        if not isinstance(node, Node):
            raise ValueError(f"node must be a Node, not {node!r:.80}")
        old = self.node(node.id)
        if _same(node, old):
            return
        order = self._links
        mine = dict.fromkeys([*self.incoming(node.id), *self.outgoing(node.id)])
        self._links = dict(order)
        for link in mine:
            self._drop_link(link)
        self._nodes[node.id] = node
        gone = []
        for link in mine:
            if self.why_not(link, upstream=frozenset()):  # the links were no loop before
                gone.append(link)
            else:
                self._put_link(link)
        self._links = {link: None for link in order if link in self._links}  # those that stay keep their places
        self._tell(GraphChange("replace", f"Change {node.title}", changed=((old, node),), unlinked=tuple(gone)))

    def move(self, places: Mapping[str, Place]) -> None:
        """Put nodes, given by their ids, at new places."""
        new = {key: dataclasses.replace(self.node(key), x=x, y=y) for key, (x, y) in places.items()}
        pairs = tuple((self._nodes[key], node) for key, node in new.items() if node != self._nodes[key])
        if pairs:
            self._nodes.update(new)
            self._tell(GraphChange("move", f"Move {pairs[0][1].title}" if len(pairs) == 1 else f"Move {len(pairs)} nodes", changed=pairs))

    def connect(self, source: str, output: str, target: str, input: str) -> Link:
        """Make a link; ``LinkError`` says which rule refuses it."""
        link = Link(source, output, target, input)
        reason = self.why_not(link)
        if reason:
            raise LinkError(reason)
        self._put_link(link)
        self._tell(GraphChange("link", "Link", linked=(link,)))
        return link

    def disconnect(self, link: Link) -> None:
        if not isinstance(link, Link) or link not in self._links:
            raise ValueError(f"there is no link {link!r:.200}")
        self._drop_link(link)
        self._tell(GraphChange("unlink", "Remove a link", unlinked=(link,)))

    def new_id(self, base: str) -> str:
        """An id that is free: ``base`` itself, or with a number after it."""
        base = _text(base, "base", MAX_ID, empty=False)
        if base not in self._nodes:
            return base
        stem, dash, number = base.rpartition("-")
        if not dash or not stem or not number.isdecimal():
            stem = base
        stem = stem[:MAX_ID - 12]
        count = self._numbers.get(stem, 2)
        while f"{stem}-{count}" in self._nodes:
            count += 1
        self._numbers[stem] = count
        return f"{stem}-{count}"

    # -- all at once

    def snapshot(self) -> State:
        """What ``restore`` brings back."""
        return dict(self._nodes), dict(self._links)

    def _put(self, state: State) -> None:
        self._nodes, links = dict(state[0]), state[1]
        self._links, self._at, self._numbers = {}, {}, {}
        for link in links:
            self._put_link(link)

    def restore(self, state: State, kind: str = "batch", name: str = "") -> None:
        """Go back to a snapshot of this graph. ``kind`` and ``name`` are for the ``GraphChange``."""
        change = difference((self._nodes, self._links), state, kind, name)
        if not change.empty:
            self._put(state)
            self._tell(change)

    @contextlib.contextmanager
    def batch(self, name: str = "Change", kind: str = "batch") -> Iterator[None]:
        """The changes inside are told as one. When an error leaves the block, none of them is made."""
        before = self.snapshot()
        self._depth += 1
        try:
            yield
        except BaseException:
            self._put(before)
            self.revision += 1
            self._depth -= 1
            for callback in list(self._taken_back):
                callback()
            raise
        self._depth -= 1
        change = difference(before, (self._nodes, self._links), kind, name)
        if not change.empty and not self._depth:
            self._tell(change)

    def copy(self) -> NodeGraph:
        """A graph with the same nodes, links and rules, and nobody watching."""
        made = NodeGraph(cycles=self.cycles, casts=self.casts)
        made._put((self._nodes, self._links))
        return made

    def watch(self, callback: Callable[[GraphChange], Any]) -> None:
        """Call ``callback(change)`` after every change."""
        if callback not in self._watchers:
            self._watchers.append(callback)

    def unwatch(self, callback: Callable[[GraphChange], Any]) -> None:
        if callback in self._watchers:
            self._watchers.remove(callback)

    # -- saving

    def to_dict(self) -> dict[str, Any]:
        """Lists, dicts, text and numbers, as ``json.dumps`` takes them. The rules (``cycles``, ``casts``) are the program's
        and are not in it."""
        return {
            "version": 1,
            "nodes": [{"id": node.id, "title": node.title, "kind": node.kind, "x": node.x, "y": node.y, "width": node.width,
                       "inputs": [dataclasses.asdict(port) for port in node.inputs], "outputs": [dataclasses.asdict(port) for port in node.outputs],
                       "rows": list(node.rows), "data": dict(node.data)} for node in self._nodes.values()],
            "links": [{"source": link.source, "output": link.output, "target": link.target, "input": link.input} for link in self._links],
        }

    @classmethod
    def from_dict(cls, data: Any, cycles: bool = False, casts: Iterable[tuple[str, str]] = ()) -> NodeGraph:
        """The reverse of ``to_dict``. The data may come from anywhere: ValueError names the first entry that is wrong."""
        if not isinstance(data, Mapping):
            raise ValueError(f"the graph must be a dict, not {data!r:.80}")
        version = data.get("version")
        if version != 1 or isinstance(version, bool):
            raise ValueError(f"version must be 1, not {version!r:.80}")
        entries: dict[str, list[Any]] = {}
        for part, most in (("nodes", MAX_NODES), ("links", MAX_LINKS)):
            found = data.get(part, [])
            if not isinstance(found, list) or len(found) > most:
                raise ValueError(f"{part} must be a list of at most {most} entries")
            entries[part] = found
        graph = cls(cycles=cycles, casts=casts)
        for index, entry in enumerate(entries["nodes"]):
            try:
                graph.add(_node_from(entry))
            except ValueError as error:
                raise ValueError(f"nodes[{index}]: {error}") from error
        links = []
        for index, entry in enumerate(entries["links"]):
            try:
                links.append(Link(**_fields(entry, Link)))
            except ValueError as error:
                raise ValueError(f"links[{index}]: {error}") from error
        graph._load(links, lambda index, problem: f"links[{index}]: {problem}")
        return graph


def _fields(entry: Any, kind: type) -> dict[str, Any]:
    """The entries of a dict that are fields of a dataclass. Others are left out: a later version may have written them."""
    if not isinstance(entry, Mapping):
        raise ValueError(f"must be a dict, not {entry!r:.80}")
    fields = dataclasses.fields(kind)
    for part in fields:
        if part.default is dataclasses.MISSING and part.default_factory is dataclasses.MISSING and part.name not in entry:
            raise ValueError(f"{part.name} is missing")
    return {part.name: entry[part.name] for part in fields if part.name in entry}


def _node_from(entry: Any) -> Node:
    values = _fields(entry, Node)
    for side in ("inputs", "outputs"):
        values[side] = [Port(**_fields(port, Port)) for port in _listed(values.get(side, []), side)]
    return Node(**values)


def _same(one: Node, other: Node) -> bool:
    """Whether two nodes are equal in a file as well, where 1, 1.0 and True in ``data`` are not the same."""
    return one == other and all(type(value) is type(other.data[key]) for key, value in one.data.items())


def difference(before: State, after: State, kind: str, name: str) -> GraphChange:
    """The change that leads from one snapshot to the other."""
    (old, old_links), (new, new_links) = before, after
    return GraphChange(
        kind, name, added=tuple(node for key, node in new.items() if key not in old), removed=tuple(node for key, node in old.items() if key not in new),
        changed=tuple((old[key], node) for key, node in new.items() if key in old and old[key] is not node and not _same(old[key], node)),
        linked=tuple(link for link in new_links if link not in old_links), unlinked=tuple(link for link in old_links if link not in new_links))


# -- sizes and places --------------------------------------------------------------------------------


def node_size(node: Node) -> tuple[int, int]:
    """Width and height of a node, in the units of the graph."""
    slots = max(len(node.inputs), len(node.outputs))
    height = HEAD + (slots * SLOT + 2 * EDGE if slots else 0) + (len(node.rows) * LINE + 2 * EDGE if node.rows else 0)
    return node.width, max(height, HEAD + 2 * EDGE)


def port_place(node: Node, side: str, name: str) -> Place:
    """The middle of a port: on the left edge for ``in``, on the right one for ``out``."""
    for index, port in enumerate(node.ports(side)):
        if port.name == name:
            return node.x + (node.width if side == "out" else 0), node.y + HEAD + EDGE + SLOT * (index + 0.5)
    raise ValueError(f"{node.title!r:.80} has no port {name!r:.80} on the side {side!r:.20}")


def layered(graph: NodeGraph, across: float = 80, down: float = 40) -> dict[str, Place]:
    """Places for all nodes, from the left top at 0, 0: every link goes to the right (but for one in each loop), nodes that
    are linked stand near each other, and parts that are not linked stand below one another. ``across`` and ``down`` are the
    spaces between the columns and between the nodes in one."""
    after = _without_loops(graph._after())
    before: dict[str, list[str]] = {key: [] for key in after}
    for key, targets in after.items():
        for target in targets:
            before[target].append(key)
    column = _columns(after, before)
    places: dict[str, Place] = {}
    top, widest, alone = 0.0, 0.0, []
    for part in _parts(after, before):
        if len(part) == 1:
            alone += part
            continue
        columns: list[list[str]] = [[] for _ in range(max(column[key] for key in part) + 1)]
        for key in part:
            columns[column[key]].append(key)
        _untangle(columns, before, after)
        sizes = {key: node_size(graph.node(key)) for key in part}
        heights = [sum(sizes[key][1] + down for key in keys) - down for keys in columns]
        left = 0.0
        for keys, height in zip(columns, heights):
            y = top + (max(heights) - height) / 2
            for key in keys:
                places[key] = left, y
                y += sizes[key][1] + down
            left += max((sizes[key][0] for key in keys), default=0) + across
        top, widest = top + max(heights) + down, max(widest, left)
    _in_rows(graph, alone, places, top, max(widest, 260 * math.sqrt(len(alone))), across, down)
    return places


def _in_rows(graph: NodeGraph, keys: list[str], places: dict[str, Place], top: float, width: float, across: float, down: float) -> None:
    """The nodes without links stand in rows below the others."""
    x, tallest = 0.0, 0.0
    for key in keys:
        wide, high = node_size(graph.node(key))
        if x and x + wide > width:
            x, top, tallest = 0.0, top + tallest + down, 0.0
        places[key] = x, top
        x, tallest = x + wide + across, max(tallest, high)


def _without_loops(after: dict[str, dict[str, None]]) -> dict[str, list[str]]:
    """The same links but for those that lead back to where a walk came from."""
    kept: dict[str, list[str]] = {key: [] for key in after}
    done: set[str] = set()
    for root in after:
        if root in done:
            continue
        path, walk = {root: None}, [(root, iter(after[root]))]
        while walk:
            key, targets = walk[-1]
            target = next(targets, None)
            if target is None:
                walk.pop()
                path.pop(key)
                done.add(key)
            elif target not in path:
                kept[key].append(target)
                if target not in done:
                    path[target] = None
                    walk.append((target, iter(after[target])))
    return kept


def _columns(after: dict[str, list[str]], before: dict[str, list[str]]) -> dict[str, int]:
    """The column of each node: one behind the last of those before it. A node that nothing leads to stands next to its first target."""
    waits = {key: len(sources) for key, sources in before.items()}
    column = dict.fromkeys(after, 0)
    ready = [key for key, count in waits.items() if not count]
    for key in ready:  # it grows while it is read
        for target in after[key]:
            column[target] = max(column[target], column[key] + 1)
            waits[target] -= 1
            if not waits[target]:
                ready.append(target)
    for key, targets in after.items():
        if targets and not before[key]:
            column[key] = min(column[target] for target in targets) - 1
    return column


def _parts(after: dict[str, list[str]], before: dict[str, list[str]]) -> Iterator[list[str]]:
    """The groups of nodes that hang together, each in the order of the graph."""
    rank, seen = {key: index for index, key in enumerate(after)}, set()
    for root in after:
        if root not in seen:
            seen.add(root)
            part = [root]
            for key in part:  # it grows while it is read
                for other in (*after[key], *before[key]):
                    if other not in seen:
                        seen.add(other)
                        part.append(other)
            yield sorted(part, key=rank.__getitem__)


def _untangle(columns: list[list[str]], before: dict[str, list[str]], after: dict[str, list[str]]) -> None:
    """Order each column by the middle of what its nodes are linked to, going right and left a few times."""
    height = {key: (index + 0.5) / len(keys) for keys in columns for index, key in enumerate(keys)}
    for sweep in range(6):
        near, line = (before, columns) if sweep % 2 == 0 else (after, columns[::-1])
        for keys in line:
            keys.sort(key=lambda key, near=near: sum(height[other] for other in near[key]) / len(near[key]) if near[key] else height[key])
            for index, key in enumerate(keys):
                height[key] = (index + 0.5) / len(keys)


# -- links as lines ----------------------------------------------------------------------------------


def _bend(across: float) -> float:
    """How far a link goes straight out of its ports before it turns, in units."""
    return min(160.0, max(30.0, abs(across) / 2))


def _curve(across: int, down: int, bend: int) -> list[Place]:
    """A link from 0, 0 to ``across``, ``down`` as a line of many short parts."""
    count = min(200, max(12, round(math.hypot(across, down) / 8)))
    points = []
    for step in range(count + 1):
        t = step / count
        one, two, three = 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3
        points.append((one * bend + two * (across - bend) + three * across, (two + three) * down))
    return points


def _clip(first: Place, second: Place, left: float, top: float, right: float, bottom: float) -> tuple[Place, Place] | None:
    """The part of a straight line that is inside a box, or None."""
    (x, y), low, high = first, 0.0, 1.0
    dx, dy = second[0] - x, second[1] - y
    for step, room in ((-dx, x - left), (dx, right - x), (-dy, y - top), (dy, bottom - y)):
        if not step:
            if room < 0:
                return None
        elif step < 0:
            low = max(low, room / step)
        else:
            high = min(high, room / step)
    if low > high:
        return None
    return (first if low == 0 else (x + low * dx, y + low * dy)), (second if high == 1 else (x + high * dx, y + high * dy))


def _shorten(first: int, last: int, size: int, room: int) -> tuple[int, int]:
    """One side of a box in a view of this size, without what lies more than ``room`` outside it. Only whole steps are cut
    off: a box that moves with the view then needs a new picture once in a while and not for every pixel."""
    most = last - first - 2 * room  # the ends keep their corners
    before = max(0, min(-room - first, most)) // TILE * TILE
    after = max(0, min(last - size - room, most - before)) // TILE * TILE
    return first + before, last - after


def _distance(x: float, y: float, first: Place, second: Place) -> float:
    """From a point to a straight line between two others."""
    dx, dy = second[0] - first[0], second[1] - first[1]
    length = dx * dx + dy * dy
    t = min(1.0, max(0.0, ((x - first[0]) * dx + (y - first[1]) * dy) / length)) if length else 0.0
    return math.hypot(first[0] + t * dx - x, first[1] + t * dy - y)


class _Shape:
    """Where everything in a graph is, worked out once for each revision of it."""

    def __init__(self, graph: NodeGraph) -> None:
        self.graph, self.revision = graph, graph.revision
        self.areas: list[tuple[str, float, float, float, float]] = []
        for node in graph.nodes:
            wide, high = node_size(node)
            self.areas.append((node.id, node.x, node.y, node.x + wide, node.y + high))
        self.hulls = [self.hull(link, *self.ends(link)) for link in graph.links]
        self.bounds = (min(area[1] for area in self.areas), min(area[2] for area in self.areas), max(area[3] for area in self.areas),
                       max(area[4] for area in self.areas)) if self.areas else None

    def ends(self, link: Link) -> tuple[Place, Place]:
        return (port_place(self.graph.node(link.source), "out", link.output), port_place(self.graph.node(link.target), "in", link.input))

    @staticmethod
    def hull(link: Link, start: Place, end: Place) -> tuple[Link, float, float, float, float]:
        """A box that the link does not leave."""
        reach = _bend(end[0] - start[0])
        return link, min(start[0], end[0] - reach), min(start[1], end[1]), max(end[0], start[0] + reach), max(start[1], end[1])


# -- the drawing ---------------------------------------------------------------------------------------


@dataclass
class _Hit:
    """What is at a place: ``kind`` is ``map``, ``port``, ``node``, ``link`` or "" for nothing. ``end`` is the end of the
    link that is near (``in`` or ``out``), if one is."""

    kind: str = ""
    node: str = ""
    spot: Spot | None = None
    link: Link | None = None
    end: str = ""


@dataclass
class _Grab:
    """What the mouse holds, or the link that the keys are making. ``start`` and ``at`` are places in the view, ``origin`` is
    the left top of the view at the start and ``held`` the place of the graph that was pressed."""

    kind: str  # nodes, link, band, pan, map or aim (the keys choose the port that a link begins at)
    start: Place
    origin: Place
    held: Place
    at: Place = (0, 0)
    moved: bool = False
    node: str = ""
    ids: tuple[str, ...] = ()
    alone: bool = False  # without a drag, only the pressed node stays chosen
    base: frozenset[str] = frozenset()  # what was chosen before the band
    fixed: Spot | None = None  # the end of a link that stays
    link: Link | None = None  # the link that is moved; None for a new one
    over: Spot | None = None
    reason: str = ""
    beyond: set[str] | None = None  # the nodes that a new link would make a loop with
    reasons: dict[Spot, str] = field(default_factory=dict)
    choices: list[Spot] = field(default_factory=list)  # of the keys
    index: int = 0
    keys: bool = False


class _Board(ctl.Control):
    """The canvas of a ``NodeEditor``: it draws the part in view and takes the mouse and the keys."""

    default_size = (640, 400)

    def __init__(self, editor: NodeEditor, state: str, zoom: float, **size: Any) -> None:
        self.editor = editor
        self.zoom = zoom
        self.origin: Place | None = None  # the place of the graph at the left top of the view; None: not shown yet
        self.fitting = False  # fit as soon as the size is known
        self.grab: _Grab | None = None
        self.hot = _Hit()
        self._shape: _Shape | None = None
        self._unit = 1.0
        self._tiles: dict[tuple[Any, ...], tk.PhotoImage] = {}  # smooth parts of links, which the picture holds on to
        self._rough: list[tuple[int, tuple[Any, ...], list[tuple[int, int]], int, int, list[Place]]] = []  # drawn the quick way
        self._cuts: dict[tuple[str, str, int], str] = {}
        self._map: tuple[Any, tk.PhotoImage] | None = None
        self._job_smooth: str | None = None
        self._job_edge: str | None = None
        self._edge_due = 0.0  # when it should run
        super().__init__(editor, state=state, **size)
        self.measure()
        aqua = self.tk.call("tk", "windowingsystem") == "aqua"
        self._others = 0x20000 | (0 if self.tk.call("tk", "windowingsystem") == "win32" else 0x8 if not aqua else 0x10)
        self._command = 0x4 | (0x8 if aqua else 0)
        middle, right = (3, 2) if aqua else (2, 3)
        self.listen("<ButtonPress-1>", self._press)
        self.listen("<B1-Motion>", self._dragged)
        self.listen("<ButtonRelease-1>", self._release)
        self.listen("<Double-Button-1>", self._double)
        self.listen(f"<ButtonPress-{middle}>", self._pan)
        self.listen(f"<B{middle}-Motion>", self._dragged)
        self.listen(f"<ButtonRelease-{middle}>", self._release)
        self.listen(f"<ButtonPress-{right}>", self._context)
        self.listen("<Motion>", self._motion)
        self.listen("<Leave>", self._leave)
        for event in ("MouseWheel", "Button-4", "Button-5"):
            self.listen(f"<{event}>", self._wheel)
        self.listen("<Key>", self._key)
        self.listen("<Unmap>", lambda _event: self.cancel())  # it comes as well when a parent or the window is hidden
        self.listen("<FocusOut>", lambda _event: self.cancel() if self.grab is not None and self.grab.keys else None)

    # -- places

    def view_size(self) -> tuple[int, int]:
        width, height = self.winfo_width(), self.winfo_height()
        return (width, height) if width > 3 and height > 3 else (int(self.cget("width")), int(self.cget("height")))

    def measure(self) -> None:
        """How many pixels a unit is at zoom 1: a row of a node has room for a line of the default font."""
        plain = self.px(100) / 100
        self._unit = plain if self.design_size else max(plain, look.line_height(self) / LINE)

    @property
    def scale_now(self) -> float:
        """Pixels of a unit of the graph."""
        return self.zoom * self._unit

    @property
    def shape(self) -> _Shape:
        graph = self.editor.graph
        if self._shape is None or self._shape.graph is not graph or self._shape.revision != graph.revision:
            self._shape = _Shape(graph)
        return self._shape

    def to_graph(self, x: float, y: float) -> Place:
        left, top = self.origin or (0, 0)
        return left + x / self.scale_now, top + y / self.scale_now

    def to_view(self, x: float, y: float) -> tuple[int, int]:
        left, top = self.origin or (0, 0)
        return round((x - left) * self.scale_now), round((y - top) * self.scale_now)

    def look_at(self, left: float, top: float) -> None:
        """Put a place of the graph at the left top, but never lose all nodes out of the view."""
        bounds, scale = self.shape.bounds, self.scale_now
        if bounds is not None:
            width, height = (side / scale for side in self.view_size())
            rest = min(40.0, width / 4, height / 4)
            left = max(bounds[0] + rest - width, min(bounds[2] - rest, left))
            top = max(bounds[1] + rest - height, min(bounds[3] - rest, top))
        if (left, top) != self.origin:
            self.origin = left, top
            self.invalidate()

    def center(self, x: float, y: float) -> None:
        width, height = self.view_size()
        self.look_at(x - width / 2 / self.scale_now, y - height / 2 / self.scale_now)

    def scroll(self, across: float, down: float) -> None:
        """Move the view over the graph, in pixels."""
        self._settle()
        left, top = self.origin or (0, 0)
        self.look_at(left + across / self.scale_now, top + down / self.scale_now)

    def set_zoom(self, zoom: float, x: float, y: float) -> None:
        """The place at ``x``, ``y`` in the view stays where it is."""
        self._settle()
        zoom = max(SMALLEST, min(LARGEST, zoom))
        if zoom == self.zoom:
            return
        place = self.to_graph(x, y)
        self.zoom = zoom
        self.look_at(place[0] - x / self.scale_now, place[1] - y / self.scale_now)
        self.invalidate()

    def fit(self) -> None:
        self.fitting = self.winfo_width() < 4
        if self.fitting:  # not shown yet: the first drawing does it
            return
        bounds = self.shape.bounds
        if bounds is None:
            return
        (width, height), room = self.view_size(), 40
        self.zoom = max(SMALLEST, min(1.0, width / self._unit / (bounds[2] - bounds[0] + room), height / self._unit / (bounds[3] - bounds[1] + room)))
        self.center((bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2)
        self.invalidate()

    def _settle(self) -> None:
        """The first look at the graph: its left top, or all of it when that was asked for."""
        if self.fitting:
            self.fit()
        if self.origin is None:
            bounds = self.shape.bounds
            if bounds is not None:
                self.look_at(bounds[0] - 30, bounds[1] - 30)

    def reveal(self, area: tuple[float, float, float, float]) -> None:
        """Scroll as little as needed to show a box of the graph; its left top when it is too large."""
        self._settle()
        width, height = (side / self.scale_now for side in self.view_size())
        left, top = self.origin or (0, 0)
        gap = min(20.0, width / 8, height / 8)
        left = min(max(left, area[2] + gap - width), area[0] - gap)
        top = min(max(top, area[3] + gap - height), area[1] - gap)
        self.look_at(left, top)

    def shift(self) -> Place:
        """How far the nodes in a drag are from their places, on the grid when the editor snaps."""
        grab = self.grab
        if grab is None or grab.kind != "nodes" or not grab.moved or self.editor.state != "normal":
            return 0, 0
        x, y = self.to_graph(*grab.at)
        node = self.editor.graph.node(grab.node)
        place = self.editor.snapped(node.x + x - grab.held[0], node.y + y - grab.held[1])
        return place[0] - node.x, place[1] - node.y

    def spot_place(self, spot: Spot) -> Place:
        """A port in the graph, with the drag that is going on."""
        x, y = port_place(self.editor.graph.node(spot[0]), spot[1], spot[2])
        if self.grab is not None and spot[0] in self.grab.ids:
            across, down = self.shift()
            return x + across, y + down
        return x, y

    def link_line(self, start: Place, end: Place) -> tuple[int, int, int, int, int]:
        """Where a link begins in the view, how far it goes, and how far straight on."""
        x, y = self.to_view(*start)
        right, bottom = self.to_view(*end)
        return x, y, right - x, bottom - y, max(1, round(_bend(end[0] - start[0]) * self.scale_now))

    # -- what is at a place

    def visible(self) -> tuple[float, float, float, float]:
        width, height = self.view_size()
        return (*self.to_graph(0, 0), *self.to_graph(width, height))

    def shown_nodes(self) -> list[tuple[str, float, float, float, float]]:
        """The boxes of the nodes in view, those on top last."""
        left, top, right, bottom = self.visible()
        room = SLOT  # ports and their marks stand out
        moving = frozenset(self.grab.ids) if self.grab is not None else frozenset()
        chosen = self.editor.chosen
        areas = [area for area in self.shape.areas
                 if area[1] < right + room and area[3] > left - room and area[2] < bottom + room and area[4] > top - room and area[0] not in moving]
        if moving:
            across, down = self.shift()
            areas += [(key, x + across, y + down, far + across, low + down) for key, x, y, far, low in self.shape.areas if key in moving
                      and x + across < right + room and far + across > left - room and y + down < bottom + room and low + down > top - room]
        return [area for area in areas if area[0] not in chosen] + [area for area in areas if area[0] in chosen]

    def port_near(self, x: float, y: float, reach: float, side: str = "", node: str = "") -> Spot | None:
        """The nearest port within ``reach`` pixels, on one side or in one node only when that is given."""
        found: Spot | None = None
        for key, left, top, right, bottom in reversed(self.shown_nodes()):
            if node and key != node:
                continue
            (first, high), (last, low) = self.to_view(left, top), self.to_view(right, bottom)
            if not (first - reach <= x <= last + reach and high - reach <= y <= low + reach):
                continue
            for which in ("in", "out"):
                if side and which != side:
                    continue
                for port in self.editor.graph.node(key).ports(which):
                    place = self.to_view(*self.spot_place((key, which, port.name)))
                    away = math.hypot(place[0] - x, place[1] - y)
                    if away <= reach:
                        found, reach = (key, which, port.name), away - 0.001
            if found or (first <= x <= last and high <= y <= low):  # a node on top covers the ports below it
                break
        return found

    def node_at(self, x: float, y: float) -> str:
        across, down = self.to_graph(x, y)
        return next((key for key, left, top, right, bottom in reversed(self.shown_nodes()) if left <= across <= right and top <= down <= bottom), "")

    def hit(self, x: float, y: float) -> _Hit:
        area = self.map_area()
        if area is not None and area[0] <= x < area[2] and area[1] <= y < area[3]:
            return _Hit("map")
        spot = self.port_near(x, y, max(self.px(8), 9 * self.scale_now)) if self.zoom >= PORTS_FROM else None
        if spot is not None:
            return _Hit("port", spot[0], spot)
        node = self.node_at(x, y)
        if node:
            return _Hit("node", node)
        near, reach = _Hit(), float(self.px(6))
        across, down = self.to_graph(x, y)
        room = reach / self.scale_now
        for link, left, top, right, bottom in self.shape.hulls:
            if left - room <= across <= right + room and top - room <= down <= bottom + room:
                ends = self.shape.ends(link)
                at_x, at_y, wide, high, bend = self.link_line(*ends)
                points = _curve(wide, high, bend)
                away = min(_distance(x - at_x, y - at_y, one, two) for one, two in zip(points, points[1:]))
                if away <= reach:
                    reach = away
                    close = 34 * self.scale_now
                    from_start, from_end = math.hypot(x - at_x, y - at_y), math.hypot(x - at_x - wide, y - at_y - high)
                    near = _Hit("link", link=link, end="" if min(from_start, from_end) > close else "out" if from_start < from_end else "in")
        return near

    # -- the overview map

    def map_area(self) -> tuple[int, int, int, int] | None:
        """Left, top, right, bottom of the map, or None when it is not shown."""
        width, height = self.view_size()
        wide, high, gap = self.px(MAP[0]), self.px(MAP[1]), self.px(10)
        if not self.editor.overview or self.shape.bounds is None or width < 2.5 * wide or height < 2.5 * high:
            return None
        return width - gap - wide, height - gap - high, width - gap, height - gap

    def _map_scale(self, area: tuple[int, int, int, int]) -> tuple[float, float, float]:
        """Pixels of the map for a unit, and the place of the graph's 0, 0 on it."""
        left, top, right, bottom = self.shape.bounds or (0, 0, 1, 1)
        room = self.px(8)
        scale = min((area[2] - area[0] - 2 * room) / (right - left), (area[3] - area[1] - 2 * room) / (bottom - top))
        return scale, (area[2] - area[0]) / 2 - (left + right) / 2 * scale, (area[3] - area[1]) / 2 - (top + bottom) / 2 * scale

    def _from_map(self, x: float, y: float) -> None:
        area = self.map_area()
        if area is not None:
            scale, across, down = self._map_scale(area)
            self.center((x - area[0] - across) / scale, (y - area[1] - down) / scale)

    # -- the mouse

    def _motion(self, event: tk.Event) -> None:
        if self.grab is not None and not self.grab.keys:  # the button came up somewhere else
            self.cancel()
        self._point(event.x, event.y)

    def _leave(self, _event: tk.Event) -> None:
        if self.grab is None:
            self._light(_Hit())

    def _point(self, x: float, y: float) -> None:
        self._light(self.hit(x, y) if self.enabled else _Hit())

    def _light(self, hit: _Hit) -> None:
        cursor = {"port": "crosshair" if self.editor.state == "normal" else "", "node": "fleur" if self.editor.state == "normal" else "", "link": "hand2",
                  "map": "hand2"}.get(hit.kind, "")
        if str(self.cget("cursor")) != cursor:
            tk.Canvas.configure(self, cursor=cursor)
        if (hit.spot, hit.link) != (self.hot.spot, self.hot.link) and not self.classic:  # the old desktops light nothing up
            self.invalidate()
        self.hot = hit

    def _take(self, kind: str, x: float, y: float, **more: Any) -> _Grab:
        self.grab = _Grab(kind, (x, y), self.origin or (0, 0), self.to_graph(x, y), (x, y), **more)
        return self.grab

    def _press(self, event: tk.Event) -> None:
        if not self.enabled:
            return
        self.cancel()
        self._settle()
        editor, x, y, add = self.editor, event.x, event.y, bool(int(event.state) & (0x1 | self._command))
        hit, change = self.hit(x, y), editor.state == "normal"
        if hit.kind == "map":
            self._take("map", x, y)
            self._from_map(x, y)
        elif hit.kind == "port" and change and hit.spot is not None:
            self._take_link(x, y, hit.spot)
        elif hit.kind in ("node", "port"):
            already = hit.node in editor.chosen
            if add:
                editor.choose(editor.chosen ^ {hit.node}, editor.chosen_links, hit.node)
            elif not already:
                editor.choose({hit.node}, (), hit.node)
            else:
                editor.choose(editor.chosen, editor.chosen_links, hit.node)
            # on_select may have removed the node or destroyed the editor
            if look.alive(self) and hit.node in editor.chosen and hit.node in editor.graph:
                self._take("nodes", x, y, node=hit.node, ids=tuple(editor.selection), alone=already and not add)
        elif hit.kind == "link" and hit.link is not None:
            links = set(editor.chosen_links) ^ {hit.link} if add else {hit.link}
            editor.choose(editor.chosen if add else (), links)
            if look.alive(self) and change and hit.end and not add and hit.link in editor.graph.links_at(hit.link.end):
                self._take("link", x, y, link=hit.link, fixed=hit.link.start if hit.end == "in" else hit.link.end)
        else:
            self._take("band", x, y, base=frozenset(editor.chosen) if add else frozenset())

    def _take_link(self, x: float, y: float, spot: Spot, **more: Any) -> _Grab:
        """Begin a link at a port, or pick up the one that goes into an input for one."""
        port, links = self.editor.graph.node(spot[0]).port(spot[1], spot[2]), self.editor.graph.links_at(spot)
        if spot[1] == "in" and links and port is not None and not port.many:
            return self._take("link", x, y, link=links[0], fixed=links[0].start, node=spot[0], **more)
        return self._take("link", x, y, fixed=spot, node=spot[0], **more)

    def _pan(self, event: tk.Event) -> None:
        if self.enabled:
            self.cancel()
            self._settle()
            self._take("pan", event.x, event.y)

    def _dragged(self, event: tk.Event) -> None:
        grab = self.grab
        if grab is None or grab.keys or (not grab.moved and math.hypot(event.x - grab.start[0], event.y - grab.start[1]) < self.px(4)):
            return
        grab.moved, grab.at = True, (event.x, event.y)
        if grab.kind == "pan":
            self.look_at(grab.origin[0] - (event.x - grab.start[0]) / self.scale_now, grab.origin[1] - (event.y - grab.start[1]) / self.scale_now)
        elif grab.kind == "map":
            self._from_map(event.x, event.y)
        else:
            if grab.kind == "nodes" and self.editor.state != "normal":
                return
            self._follow(grab)
            if self._job_edge is None and self._over_edge(grab) != (0, 0):
                self._edge_soon(EDGE_MS)
        self.invalidate()

    def _over_edge(self, grab: _Grab) -> tuple[int, int]:
        """The way the view goes on while the pointer is at its edge."""
        near = self.px(16)
        return tuple(-1 if value < near else 1 if value > size - near else 0 for value, size in zip(grab.at, self.view_size()))  # type: ignore[return-value]

    def _edge_soon(self, delay: int) -> None:
        self._edge_due = time.monotonic() + delay / 1000
        self._job_edge = look.later(self, self._edge, delay)

    def _edge(self) -> None:
        self._job_edge = None
        grab = self.grab
        if grab is None or not grab.moved:
            return
        across, down = self._over_edge(grab)
        if (across, down) != (0, 0):
            step = self.px(12) / self.scale_now
            left, top = self.origin or (0, 0)
            self.origin = left + across * step, top + down * step  # a node may go where no other one is
            self._follow(grab)
            self.invalidate()
            late = max(0.0, time.monotonic() - self._edge_due)  # drawing takes longer than a step: leave time for everything else
            self._edge_soon(min(SLOWEST_EDGE_MS, EDGE_MS + round(2000 * late)))

    def _follow(self, grab: _Grab) -> None:
        """The loose end of a link looks for a port: near the pointer, or in the node under it."""
        if grab.kind != "link" or grab.fixed is None:
            return
        side = "in" if grab.fixed[1] == "out" else "out"
        x, y = grab.at
        spot = self.port_near(x, y, max(self.px(10), 14 * self.scale_now), side)
        node = "" if spot is not None else self.node_at(x, y)
        if node and node != grab.fixed[0]:
            ports = [(node, side, port.name) for port in self.editor.graph.node(node).ports(side)]
            ports.sort(key=lambda one: (bool(self.reason(grab, one)), abs(self.to_view(*self.spot_place(one))[1] - y)))
            spot = ports[0] if ports else None
        grab.over = spot
        grab.reason = self.reason(grab, spot) if spot is not None else ""
        if spot is None and node and grab.link is not None:  # only an empty place takes the link away
            name = f"{self.editor.graph.node(node).title:.80}"
            grab.reason = f"the link already {'begins' if side == 'in' else 'ends'} at {name}" if node == grab.fixed[0] else f"{name} has no {side}put"

    def joined(self, grab: _Grab, spot: Spot) -> Link:
        """The link that a drag makes when it ends at ``spot``."""
        assert grab.fixed is not None
        first, last = (grab.fixed, spot) if grab.fixed[1] == "out" else (spot, grab.fixed)
        return Link(first[0], first[2], last[0], last[2])

    def reason(self, grab: _Grab, spot: Spot) -> str:
        """Why the link of a drag cannot end at a port, or ""."""
        if spot not in grab.reasons:
            graph, link = self.editor.graph, self.joined(grab, spot)
            assert grab.fixed is not None
            if grab.beyond is None:  # once for the drag, not for every port
                grab.beyond = (graph.upstream if grab.fixed[1] == "out" else graph.downstream)(grab.fixed[0], grab.link)
            grab.reasons[spot] = graph.why_not(link, grab.link, {link.target} if spot[0] in grab.beyond else ())
        return grab.reasons[spot]

    def allowed_spots(self, everywhere: bool = True) -> set[Spot]:
        """The ports where the link of the present drag may end."""
        grab = self.grab
        if grab is None or grab.fixed is None:
            return set()
        side = "in" if grab.fixed[1] == "out" else "out"
        nodes = self.editor.graph.nodes if everywhere else [self.editor.graph.node(area[0]) for area in self.shown_nodes()]
        return {spot for node in nodes for port in node.ports(side) if not self.reason(grab, spot := (node.id, side, port.name))}

    def _release(self, event: tk.Event) -> None:
        grab = self.grab
        if grab is None or grab.keys:
            return
        editor, shift, band = self.editor, self.shift(), self.band_nodes()
        self._let_go()
        if grab.kind == "band":
            editor.choose(band, ())
        elif grab.kind == "nodes" and grab.moved and editor.state == "normal":
            editor.move_nodes(grab.ids, *shift)
        elif grab.kind == "nodes" and grab.alone:
            editor.choose({grab.node}, (), grab.node)
        elif grab.kind == "link" and not grab.moved and grab.node:  # a click on a port
            editor.choose({grab.node}, (), grab.node)
        elif grab.kind == "link" and grab.moved:
            editor.drop_link(grab, self)
        if look.alive(self):
            self._point(event.x, event.y)

    def _let_go(self) -> None:
        self.grab = None
        if self._job_edge is not None:
            look.cancel_later(self, self._job_edge)
            self._job_edge = None
        if self.origin is not None:
            self.look_at(*self.origin)  # the drag may have moved the view away from all nodes
        self.invalidate()

    def cancel(self) -> bool:
        """Give up a drag, or the link that the keys are making; True when there was one."""
        if self.grab is None:
            return False
        if self.grab.keys:
            self.editor.say("")
        self._let_go()
        return True

    def band(self) -> tuple[float, float, float, float] | None:
        """The frame that is being drawn over the nodes, in the graph."""
        grab = self.grab
        if grab is None or grab.kind != "band" or not grab.moved:
            return None
        x, y = self.to_graph(*grab.at)
        return min(x, grab.held[0]), min(y, grab.held[1]), max(x, grab.held[0]), max(y, grab.held[1])

    def band_nodes(self) -> frozenset[str]:
        """What is chosen once the frame is let go."""
        frame = self.band()
        base = self.grab.base if self.grab is not None else frozenset()
        if frame is None:
            return base
        left, top, right, bottom = frame
        return base | {key for key, x, y, far, low in self.shape.areas if x <= right and far >= left and y <= bottom and low >= top}

    def _double(self, event: tk.Event) -> str:
        if self.enabled:
            hit = self.hit(event.x, event.y)
            if hit.kind == "node":
                self.cancel()
                self.editor.choose({hit.node}, (), hit.node)
                if look.alive(self):
                    self.editor.open_current()
            else:
                self._press(event)  # two quick clicks at a port or an empty place are two clicks
        return "break"

    def _context(self, event: tk.Event) -> None:
        if not self.enabled:
            return
        self.cancel()
        self._settle()
        self.focus_set()
        hit = self.hit(event.x, event.y)
        if hit.kind == "map":
            return
        if hit.node and hit.node not in self.editor.chosen:
            self.editor.choose({hit.node}, (), hit.node)
        elif hit.link is not None and hit.link not in self.editor.chosen_links:
            self.editor.choose((), {hit.link})
        elif not hit.kind:
            self.editor.choose((), ())
        if look.alive(self):
            self.editor.open_menu(event.x, event.y)

    def _wheel(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        step = navigation._wheel_step(event)
        if int(event.state) & 0x1:
            self.scroll(step * self.px(60), 0)
        else:
            self.editor.zoom_by(-step, (event.x, event.y))
        if self.grab is not None and not self.grab.keys:
            self.grab.start, self.grab.origin = self.grab.at, self.origin or (0, 0)
            self._follow(self.grab)
        return "break"

    # -- the keys

    def _key(self, event: tk.Event) -> str | None:
        state, name = int(event.state), str(event.keysym)
        if not self.enabled or state & self._others:  # Alt belongs to the program
            return None
        shift, command = bool(state & 0x1), bool(state & self._command)
        name = {"KP_Enter": "Return", "KP_Add": "plus", "equal": "plus", "KP_Subtract": "minus", "KP_0": "0", "BackSpace": "Delete", "KP_Delete": "Delete",
                "KP_Left": "Left", "KP_Right": "Right", "KP_Up": "Up", "KP_Down": "Down", "KP_Home": "Home", "KP_End": "End"}.get(name, name)
        if len(name) == 1:
            name = name.lower()  # Shift and Caps Lock give the capital letter
        if self.grab is not None:
            if self.grab.keys:
                if not command and self._aim_key(name):
                    return "break"
            elif name == "Escape":
                self.cancel()
                return "break"
        editor = self.editor
        if name == "Escape" and (editor.chosen or editor.chosen_links):
            editor.choose((), ())
            return "break"
        if name in ARROWS:
            across, down = ARROWS[name]
            if not command:
                self.cancel()
                editor.go(across, down, shift)
            elif editor.chosen:
                self.cancel()
                editor.nudge(across * (5 if shift else 1), down * (5 if shift else 1))
            else:
                self.scroll(across * self.px(60), down * self.px(60))
            return "break"
        actions: dict[str, Callable[[], Any]] = {
            "c": editor.copy, "x": editor.cut, "v": editor.paste, "d": editor.duplicate, "a": editor.select_all, "y": editor.redo,
            "z": editor.redo if shift else editor.undo} if command else {
            "Home": lambda: editor.go_to_end(0), "End": lambda: editor.go_to_end(-1), "Return": editor.open_current, "Delete": editor.delete_selection,
            "l": editor.start_link, "f": editor.fit, "0": lambda: setattr(editor, "zoom", 1), "plus": lambda: editor.zoom_by(1),
            "minus": lambda: editor.zoom_by(-1), "Insert": editor.open_menu, "Menu": editor.open_menu}
        if name == "F10" and shift:
            actions["F10"] = editor.open_menu
        if name not in actions:
            return None
        if name not in ("plus", "minus"):
            self.cancel()
        actions[name]()
        return "break"

    def aim(self, node: str) -> None:
        """The keys begin a link at a node."""
        self.cancel()
        owner = self.editor.graph.node(node)
        spots = [(node, side, port.name) for side in ("out", "in") for port in owner.ports(side)]
        if not spots:
            self.editor.say(f"{owner.title} has no ports")
            return
        self.editor.say("Up and Down choose a port, Enter goes on, Delete removes its links, Escape gives up", keep=True)
        self._take("aim", 0, 0, choices=spots, keys=True)
        self.editor.see(node)
        self.invalidate()

    def _aim_key(self, name: str) -> bool:
        """A key while a link is made without the mouse; True when it was for that."""
        grab = self.grab
        assert grab is not None
        if name in ARROWS:
            grab.index = (grab.index + (1 if name in ("Down", "Right") else -1)) % len(grab.choices)
            if grab.kind == "link":
                self._reach(grab)
            self.invalidate()
        elif name == "Escape":
            self.cancel()
        elif name == "Return" and grab.kind == "aim":
            self._aim_on(grab.choices[grab.index])
        elif name == "Return":
            self.cancel()
            self.editor.drop_link(grab, self)
        elif name == "Delete" and grab.kind == "aim":
            links = self.editor.graph.links_at(grab.choices[grab.index])
            self.cancel()
            self.editor.unlink(links)
        else:
            return name != "Tab" and len(name) == 1  # a letter does not start something else half way
        return True

    def _aim_on(self, spot: Spot) -> None:
        """The port is chosen: go through those that may take the link, the nearest first."""
        self.cancel()
        grab = self._take_link(0, 0, spot, keys=True, moved=True)
        assert grab.fixed is not None
        x, y = self.spot_place(grab.fixed)

        def away(one: Spot) -> tuple[float, Spot]:
            place = self.spot_place(one)
            return math.hypot(place[0] - x, place[1] - y), one

        now = None if grab.link is None else grab.link.end if grab.fixed == grab.link.start else grab.link.start
        grab.choices = sorted((one for one in self.allowed_spots() if one != now), key=away)
        if not grab.choices:
            self.cancel()
            self.editor.say(f"No port can take a link from {spot[2]!r}")
            return
        self.editor.say("The arrows choose where the link goes, Enter links, Escape gives up", keep=True)
        self._reach(grab)
        self.invalidate()

    def _reach(self, grab: _Grab) -> None:
        grab.over = grab.choices[grab.index]
        self.editor.see(grab.over[0])

    # -- drawing

    def backdrop(self) -> str:
        palette = look.colours(self, self._override)
        return palette["surface_alt"] if not self.enabled else palette["surface"] if self.classic else palette["window"]

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self.measure()
        self._settle()
        if self._job_smooth is not None:
            look.cancel_later(self, self._job_smooth)
            self._job_smooth = None
        self._rough = []
        if len(self._cuts) > 4000:
            self._cuts.clear()
        if self.editor.show_grid:
            self._draw_grid(width, height, palette)
        self._draw_links(palette)
        nodes = self.shown_nodes()
        size = 0.05 * max(1, round(self.zoom * 20))
        fonts = {"title": self.font(size, "bold"), "text": self.font(size * 0.95)}
        chosen = self.band_nodes() if self.grab is not None and self.grab.kind == "band" else self.editor.chosen
        allowed = self.allowed_spots(everywhere=False) if self.grab is not None and self.grab.kind == "link" and self.grab.moved else None
        for key, left, top, right, bottom in nodes:
            x, y = self.to_view(left, top)
            wide, high = max(3, round((right - left) * self.scale_now)), max(3, round((bottom - top) * self.scale_now))
            self._draw_node(self.editor.graph.node(key), (x, y, x + wide, y + high), key in chosen, allowed, fonts, palette)
        self._draw_grab(width, height, palette)
        self._draw_map(palette)
        self._draw_notice(width, height, palette)
        if self._rough:  # while something moves the quick lines stay
            self._job_smooth = look.later(self, self._smooth, SMOOTH_MS)

    def _draw_grid(self, width: int, height: int, palette: dict[str, str]) -> None:
        step, back = float(self.editor.grid_size), self.backdrop()
        while step * self.scale_now < self.px(14):
            step *= 5
        weak, strong = (look.blend(self, back, palette["border"], share * (0.5 if self.classic else 1)) for share in (0.35, 0.7))
        left, top, right, bottom = self.visible()
        for index in range(math.floor(left / step), math.ceil(right / step) + 1):
            x = self.to_view(index * step, 0)[0]
            self.create_line(x, 0, x, height, fill=strong if index % 5 == 0 else weak, tags="grid")
        for index in range(math.floor(top / step), math.ceil(bottom / step) + 1):
            y = self.to_view(0, index * step)[1]
            self.create_line(0, y, width, y, fill=strong if index % 5 == 0 else weak, tags="grid")

    def type_colour(self, port: Port | None, palette: dict[str, str]) -> str:
        """The colour of a port and of the links from it."""
        if not self.enabled:
            return palette["text_disabled"]
        named = self.editor.colours.get(port.type, "") if port is not None else ""
        return palette.get(named, named) or palette["text" if self.classic else "text_muted"]

    # -- links

    def _draw_links(self, palette: dict[str, str]) -> None:
        editor, grab = self.editor, self.grab
        left, top, right, bottom = self.visible()
        moving = frozenset(grab.ids) if grab is not None and grab.moved and grab.kind == "nodes" else frozenset()
        across, down = self.shift()
        shown = []
        for hull in self.shape.hulls:
            link = hull[0]
            if moving and (link.source in moving or link.target in moving):
                start, end = self.shape.ends(link)
                start = (start[0] + across, start[1] + down) if link.source in moving else start
                end = (end[0] + across, end[1] + down) if link.target in moving else end
                hull = self.shape.hull(link, start, end)
            elif hull[1] > right or hull[3] < left or hull[2] > bottom or hull[4] < top:
                continue
            else:
                start, end = self.shape.ends(link)
            if hull[1] <= right and hull[3] >= left and hull[2] <= bottom and hull[4] >= top:
                shown.append((link, start, end))
        used: set[tuple[Any, ...]] = set()
        thick = max(1.0, min(5.0, round(8 * self.zoom * self._unit) / 4))
        held = grab.link if grab is not None and grab.kind == "link" and grab.moved else None
        accent = look.style_colour(self, "focus", palette["accent"])
        for link, start, end in sorted(shown, key=lambda one: one[0] in editor.chosen_links):
            if link == held:
                continue
            chosen = link in editor.chosen_links and self.enabled
            colour = accent if chosen else self.type_colour(editor.graph.node(link.source).port("out", link.output), palette)
            bold = chosen or (link == self.hot.link and not self.classic and self.enabled)
            self._draw_link(self.link_line(start, end), colour, thick + max(1.0, thick / 2) if bold else thick, used)
        if len(self._tiles) > 300:
            self._tiles = {key: tile for key, tile in self._tiles.items() if key in used}

    def _draw_link(self, line: tuple[int, int, int, int, int], colour: str, thick: float, used: set[tuple[Any, ...]]) -> None:
        """Smooth pictures of its parts where they are known, else a quick line that ``_smooth`` replaces."""
        x, y, across, down, bend = line
        points = _curve(across, down, bend)
        width, height = self.view_size()
        room = math.ceil(thick) + 2
        cut = (-x - room, -y - room, width - x + room, height - y + room)
        parts = [part for one, two in zip(points, points[1:]) if (part := _clip(one, two, *cut)) is not None]
        if not parts:
            return
        places: dict[tuple[int, int], None] = {}
        for (ax, ay), (bx, by) in parts:
            for column in range(math.floor((min(ax, bx) - room) / TILE), math.floor((max(ax, bx) + room) / TILE) + 1):
                for row in range(math.floor((min(ay, by) - room) / TILE), math.floor((max(ay, by) + room) / TILE) + 1):
                    places[column, row] = None
        key = (across, down, bend, thick, colour)
        used.update((*key, *place) for place in places)
        if all((*key, *place) in self._tiles for place in places):
            for place in places:
                self.stamp(self._tiles[*key, *place], x + place[0] * TILE, y + place[1] * TILE, tags="link")
            return
        runs: list[list[Place]] = []
        for one, two in parts:
            if runs and runs[-1][-1] == one:
                runs[-1].append(two)
            else:
                runs.append([one, two])
        for index, run in enumerate(runs):
            item = self.create_line(*(value for px, py in run for value in (x + px, y + py)), fill=colour, width=thick, capstyle="round", joinstyle="round",
                                    tags="link")
            self._rough.append((item, key, list(places) if index == 0 else [], x, y, points))

    def _smooth(self) -> None:
        """Put pictures with smooth edges in the place of quick lines, a few at a time so that the window goes on working."""
        self._job_smooth = None
        budget = 16
        while self._rough and budget > 0:
            item, key, places, x, y, points = self._rough.pop(0)
            across, down, bend, thick, colour = key
            for place in places:
                if (*key, *place) not in self._tiles:
                    self._tiles[*key, *place] = self._tile(points, place, thick, colour)
                    budget -= 1
                picture = self.stamp(self._tiles[*key, *place], x + place[0] * TILE, y + place[1] * TILE, tags="link")
                self.tag_lower(picture, item)
            self.delete(item)
        if self._rough:
            self._job_smooth = look.later(self, self._smooth, 1)

    def _tile(self, points: list[Place], place: tuple[int, int], thick: float, colour: str) -> tk.PhotoImage:
        """The part of a link in one square of the grid that begins where the link begins."""
        left, top, room = place[0] * TILE, place[1] * TILE, thick + 2
        near = [index for index, (one, two) in enumerate(zip(points, points[1:]))
                if min(one[0], two[0]) <= left + TILE + room and max(one[0], two[0]) >= left - room
                and min(one[1], two[1]) <= top + TILE + room and max(one[1], two[1]) >= top - room]
        lines = [([(x - left, y - top) for x, y in points[near[0]:near[-1] + 2]], thick, colour)] if near else []
        return tk.PhotoImage(master=self, data=paint.strokes_png(self, TILE, TILE, lines), format="png")

    # -- nodes

    def _fit(self, font: Any, text: str, width: int) -> str:
        key = (str(font), text, width)
        found = self._cuts.get(key)
        if found is None:
            found = self._cuts[key] = ctl.fit_text(font, " ".join(text[:400].split()), width)
        return found

    def _cut_box(self, left: int, top: int, right: int, bottom: int, radius: float, fill: str = "", width: float = 1, relief: str = "",
                 **options: Any) -> None:
        """``round_rect`` for a box that may be much larger than the view: only the part near the view becomes a picture."""
        wide, high = self.view_size()
        room = math.ceil(2 * radius + 2 * width) + self.px(8)
        (first, last), (begin, end) = _shorten(left, right, wide, room), _shorten(top, bottom, high, room)
        shape = paint.shape_of(self)
        shades = next(((light, dark) for name, light, dark in shape.shades if name == relief), None)
        if fill and shades is not None and (begin, end) != (top, bottom):  # the shade belongs to the whole height
            rim, colour = len(getattr(shape, relief)) * paint.unit_of(self), paint.rgb(self, fill)
            start = low = max(top + rim, begin)
            high = min(bottom - rim, end)
            before: paint.RGB | None = None
            for y in range(low, high + 1):
                now = paint.tint(colour, shades[0] + (shades[1] - shades[0]) * (y - top) / max(1, bottom - top - 1)) if y < high else None
                if now != before:
                    if before is not None:
                        self.create_rectangle(first + rim, start, last - rim, y, fill=f"#{bytes(before).hex()}", width=0, tags=options.get("tags", ""))
                    start, before = y, now
            fill = ""
        self.round_rect(first, begin, last, end, radius, fill=fill, width=width, relief=relief, **options)

    def _draw_node(self, node: Node, box: tuple[int, int, int, int], chosen: bool, allowed: set[Spot] | None, fonts: dict[str, Any],
                   palette: dict[str, str]) -> None:
        left, top, right, bottom = box
        scale, classic, enabled = self.scale_now, self.classic, self.enabled
        thin, pad = max(1, round(scale)), round(10 * scale)
        head = min(bottom, top + round(HEAD * scale))
        focused = self._focused and enabled
        radius = 8 * scale
        ink = self.ink(palette)
        if classic:
            rim = press.classic_inset(self)
            self._cut_box(left, top, right, bottom, radius, fill=palette["window"], tags="node", relief="raised")
            if chosen and enabled:
                fill, ink = look.chosen(self, palette, focused)
                self.create_rectangle(left + rim, top + rim, right - rim, max(top + rim, head - 1), fill=fill, width=0, tags="head")
        else:
            line = look.style_colour(self, "focus", palette["accent"]) if chosen and enabled else palette["border"]
            thick = self.px(2) if chosen and enabled else 1
            fill = palette["surface"] if enabled else palette["window"]
            strip = palette["accent_soft"] if chosen and enabled else look.blend(self, fill, palette["text"], 0.06)
            if chosen and enabled and look.solid(self):  # high contrast: the title is filled and the outline is thick
                strip, ink = look.chosen(self, palette, focused)
                thick = look.focus_width(self)
            self._cut_box(left, top, right, bottom, radius, fill=fill, tags="node")
            self._cut_box(left, top, right, head, radius, fill=strip, tags="head", corners="top")
            self._cut_box(left, top, right, bottom, radius, outline=line, width=thick, tags="edge")
        if node.id == self.editor.current and focused:
            gap = self.px(3)
            self._cut_box(left - gap, top - gap, right + gap, bottom + gap, radius + gap, outline=look.style_colour(self, "focus", palette["accent"]),
                          width=1 if not classic else self.px(2), tags="ring")
        if self.zoom >= TITLE_FROM:
            text = self._fit(fonts["title"], node.title, right - left - 2 * pad)
            self.create_text(left + pad, (top + head) // 2, text=text, font=fonts["title"], fill=ink, anchor="w", tags="title")
        slots = max(len(node.inputs), len(node.outputs))
        if node.rows and self.zoom >= TEXT_FROM:
            self._draw_rows(node, left, top + (HEAD + (slots * SLOT + 2 * EDGE if slots else 0)) * scale, right, bottom, thin, fonts["text"], palette)
        if self.zoom < PORTS_FROM:
            return
        for side, ports in (("in", node.inputs), ("out", node.outputs)):
            other = node.outputs if side == "in" else node.inputs
            for index, port in enumerate(ports):
                x, y = left if side == "in" else right, round(top + (HEAD + EDGE + SLOT * (index + 0.5)) * scale)
                self._draw_port((node.id, side, port.name), port, x, y, allowed, palette)
                if self.zoom >= TEXT_FROM:
                    room = (right - left) // 2 - round(14 * scale) if index < len(other) else right - left - 2 * round(12 * scale)
                    self.create_text(x + (round(12 * scale) if side == "in" else -round(12 * scale)), y, anchor="w" if side == "in" else "e",
                                     text=self._fit(fonts["text"], port.label or port.name, room), font=fonts["text"], fill=self.ink(palette), tags="label")

    def _draw_rows(self, node: Node, left: int, top: float, right: int, bottom: int, thin: int, font: Any, palette: dict[str, str]) -> None:
        """The text of a node: in a white field in a classic style, below a thin line in the modern one."""
        scale, inset = self.scale_now, round(8 * self.scale_now)
        first, colour = round(top + EDGE * scale), self.ink(palette, "text" if self.classic else "text_muted")
        if self.classic:
            rim = press.classic_inset(self)
            self._cut_box(left + inset - rim, first - rim, right - inset + rim, bottom - round(EDGE * scale) + rim, 0,
                          fill=palette["surface" if self.enabled else "surface_alt"], tags="field", relief="sunken")
            inset += round(3 * scale)
        elif node.inputs or node.outputs:
            self.create_rectangle(left + thin, round(top), right - thin, round(top) + 1, fill=palette["border"], width=0, tags="rule")
        for index, row in enumerate(node.rows):
            self.create_text(left + inset, round(first + LINE * (index + 0.5) * scale), text=self._fit(font, row, right - left - 2 * inset), font=font,
                             fill=colour, anchor="w", tags="row")

    def _draw_port(self, spot: Spot, port: Port, x: int, y: int, allowed: set[Spot] | None, palette: dict[str, str]) -> None:
        grab, scale = self.grab, self.scale_now
        half = max(2, round((6 if self.classic else 5) * scale))
        colour, field_colour = self.type_colour(port, palette), palette["surface"] if self.enabled else palette["surface_alt"]
        accent = look.style_colour(self, "focus", palette["accent"])
        linked = bool(self.editor.graph.links_at(spot))
        aimed = grab is not None and ((grab.kind == "aim" and grab.choices[grab.index] == spot) or grab.over == spot)
        if allowed is not None and spot not in allowed and grab is not None and spot != grab.fixed:
            colour = look.blend(self, colour, palette["window"], 0.65)  # it cannot take the link
        if allowed is not None and spot in allowed or aimed:
            reach = half + self.px(5 if aimed else 3)
            line = palette["danger"] if aimed and grab is not None and grab.reason else accent
            self.disc(x, y, reach, outline=line, width=self.px(2), tags="aim" if aimed and grab is not None and grab.kind == "aim" else "allowed")
        elif self.hot.spot == spot and self.enabled and not self.classic:
            self.disc(x, y, half + self.px(3), fill=palette["accent_soft"], outline=accent, width=1, tags="lit")
        if self.classic:
            self.round_rect(x - half, y - half, x + half, y + half, 0, fill=field_colour, tags="port", relief="sunken")
            inner = half - press.classic_inset(self) - 1
            if linked and inner > 0:
                self.create_rectangle(x - inner, y - inner, x + inner, y + inner, fill=colour, width=0, tags="dot")
        else:
            self.disc(x, y, half, fill=colour if linked else field_colour, outline=colour, width=max(1.0, 1.5 * scale), tags="port")

    # -- on top

    def _draw_grab(self, width: int, height: int, palette: dict[str, str]) -> None:
        grab, accent = self.grab, look.style_colour(self, "focus", palette["accent"])
        if grab is None:
            return
        frame = self.band()
        if frame is not None:
            (left, top), (right, bottom) = self.to_view(*frame[:2]), self.to_view(*frame[2:])
            low = [max(-10, min(limit + 10, value)) for value, limit in ((left, width), (top, height), (right, width), (bottom, height))]
            self.create_rectangle(*low, outline=palette["text"] if self.classic else accent, dash=(4, 3), width=1, tags="band")
        if grab.kind != "link" or not grab.moved or grab.fixed is None:
            return
        fixed, loose = self.spot_place(grab.fixed), self.spot_place(grab.over) if grab.over is not None else self.to_graph(*grab.at)
        start, end = (fixed, loose) if grab.fixed[1] == "out" else (loose, fixed)
        x, y, across, down, bend = self.link_line(start, end)
        colour = palette["danger"] if grab.reason else accent
        far = 2000  # X11 wraps far places round
        line = _curve(across, down, bend)
        points = [part for one, two in zip(line, line[1:])
                  if (part := _clip(one, two, -x - far, -y - far, width - x + far, height - y + far)) is not None]
        if points:
            flat = [x + points[0][0][0], y + points[0][0][1]]
            for _one, two in points:
                flat += [x + two[0], y + two[1]]
            self.create_line(*flat, fill=colour, width=max(2, round(2 * self.scale_now)), dash=(6, 4), tags="loose")
        if grab.reason:
            self._bubble(grab.at[0] + self.px(14), grab.at[1] + self.px(16), grab.reason, "reason", width, height, palette)

    def _bubble(self, x: float, y: float, text: str, tag: str, width: int, height: int, palette: dict[str, str]) -> None:
        """Some words on a small box that stays inside the view."""
        font, pad = self.font(0.95), self.px(8)
        text = self._fit(font, text, max(10, width - 4 * pad))
        wide, high = font.measure(text) + 2 * pad, look.line_height(self) + pad
        x, y = max(2, min(round(x), width - wide - 2)), max(2, min(round(y), height - high - 2))
        if self.classic:
            self.round_rect(x, y, x + wide, y + high, 0, fill=look.TIP, outline=palette["text"], tags=tag)
        else:
            self.round_rect(x, y, x + wide, y + high, self.px(6), fill=palette["surface"], outline=palette["border"], tags=tag)
        self.create_text(x + pad, y + high // 2, text=text, font=font, fill=palette["text"], anchor="w", tags=tag)

    def _draw_notice(self, width: int, height: int, palette: dict[str, str]) -> None:
        if self.editor.notice:
            self._bubble(self.px(10), height, self.editor.notice, "notice", width, height - self.px(8), palette)

    def _draw_map(self, palette: dict[str, str]) -> None:
        area = self.map_area()
        if area is None:
            return
        left, top, right, bottom = area
        rim = press.classic_inset(self) if self.classic else 1
        self.round_rect(left, top, right, bottom, 0 if self.classic else self.px(6), fill=palette["surface"] if self.enabled else palette["surface_alt"],
                        outline="" if self.classic else palette["border"], tags="map", relief="sunken")
        scale, across, down = self._map_scale(area)
        self.stamp(self._map_picture(area, palette), left, top, tags="map")
        view = self.visible()
        low_x, low_y = left + rim, top + rim
        frame = [max(low, min(high, value)) for value, low, high in (
            (left + across + view[0] * scale, low_x, right - rim - 1), (top + down + view[1] * scale, low_y, bottom - rim - 1),
            (left + across + view[2] * scale, low_x, right - rim - 1), (top + down + view[3] * scale, low_y, bottom - rim - 1))]
        self.create_rectangle(*(round(value) for value in frame), outline=self.ink(palette) if self.classic else self.faded(palette["accent"], palette),
                              width=1, tags="map")

    def _map_picture(self, area: tuple[int, int, int, int], palette: dict[str, str]) -> tk.PhotoImage:
        """All nodes as small boxes in one picture, made again when the graph, the selection or the colours change."""
        width, height = area[2] - area[0], area[3] - area[1]
        plain = self.ink(palette, "text_muted")
        strong = look.style_colour(self, "focus", palette["accent"]) if self.enabled else plain
        key = (self.shape, frozenset(self.editor.chosen), width, height, plain, strong)
        if self._map is not None and self._map[0] == key:
            return self._map[1]
        scale, across, down = self._map_scale(area)
        rows = [bytearray(width * 4) for _ in range(height)]
        for strongly in (False, True):
            pixel = bytes((*paint.rgb(self, strong if strongly else plain), 255))
            for name, x, y, far, low in self.shape.areas:
                if (name in self.editor.chosen) == strongly:
                    first, last = max(0, round(across + x * scale)), min(width, max(round(across + x * scale) + 2, round(across + far * scale)))
                    begin, end = max(0, round(down + y * scale)), min(height, max(round(down + y * scale) + 2, round(down + low * scale)))
                    for row in rows[begin:end]:
                        row[first * 4:last * 4] = pixel * (last - first)
        picture = tk.PhotoImage(master=self, data=paint.png(width, height, [bytes(row) for row in rows]), format="png")
        self._map = key, picture
        return picture

    # -- life

    def _apply_enabled(self) -> None:
        if not self.enabled:
            self.cancel()
            self.hot = _Hit()
            tk.Canvas.configure(self, cursor="")

    def _forget(self, event: tk.Event) -> None:
        if event.widget is self:
            for job in (self._job_smooth, self._job_edge):
                if job is not None:
                    look.cancel_later(self, job)
            self._job_smooth = self._job_edge = self.grab = None
        super()._forget(event)


# -- the widget ----------------------------------------------------------------------------------------


class NodeEditor(look.StateOption, tk.Frame):
    """Shows a ``NodeGraph`` and lets the user change it. See the module text.

    ``menu`` is a list of menu items (see ``navigation.PopupMenu``) or a function that gets the place in the graph and returns
    one. ``colours`` gives types of ports a colour, by a name of the palette or as ``#rrggbb``. ``history`` is an
    ``undo.UndoManager`` of the program that takes the steps; without one the editor has its own."""

    STATES = ("normal", "readonly", "disabled")

    def __init__(self, master: tk.Misc, graph: NodeGraph | None = None, zoom: float = 1.0, snap: bool = True, grid: int = 20, show_grid: bool = True,
                 overview: bool = True, menu: Any = None, colours: Mapping[str, str] | None = None, variable: tk.Variable | None = None,
                 history: undo.UndoManager | None = None, on_change: Callable[[GraphChange], Any] | None = None,
                 on_select: Callable[[list[Node]], Any] | None = None, on_open: Callable[[Node], Any] | None = None, state: str = "normal",
                 **options: Any) -> None:
        self._check_state(state)
        zoom = self._check_zoom(zoom)
        self._grid_size = ctl.whole(grid, "grid", 1, 1000)
        for name, value in (("snap", snap), ("show_grid", show_grid), ("overview", overview)):
            self._check_flag(value, name)
        self._snap, self._show_grid, self._overview = snap, show_grid, overview
        for name, call in (("on_change", on_change), ("on_select", on_select), ("on_open", on_open)):
            press.handler(call, name)
        self.on_change, self.on_select, self.on_open = on_change, on_select, on_open
        if variable is not None and not isinstance(variable, tk.Variable):
            raise ValueError(f"variable must be a tk.Variable or None, not {variable!r}")
        if isinstance(variable, (tk.IntVar, tk.DoubleVar, tk.BooleanVar)):
            raise ValueError(f"variable holds the id of a node: it must be a StringVar, not {type(variable).__name__}")
        if history is not None and not isinstance(history, undo.UndoManager):
            raise ValueError(f"history must be an UndoManager or None, not {history!r}")
        self._menu = self._check_menu(menu)
        self._graph = self._check_graph(NodeGraph() if graph is None else graph)
        self.colours = self._check_colours(master, colours)
        self.chosen: frozenset[str] = frozenset()
        self.chosen_links: frozenset[Link] = frozenset()
        self._current: str | None = None
        self.last_change: GraphChange | None = None
        self.notice = ""  # words at the bottom, such as why a change was refused
        self._job_notice: str | None = None
        self._pasted: tuple[str, int] = ("", 0)
        self._next: tuple[str, ...] | None = None  # what the change that is being made chooses
        self._merge: Any = None
        self.variable = variable
        size = {name: options.pop(name) for name in ("width", "height") if name in options}  # of the view, in screen pixels
        super().__init__(master, borderwidth=0, highlightthickness=0, takefocus=0, **options)
        self._init_state(state)
        self.backing = look.Backing(self)
        self.board = _Board(self, "disabled" if state == "disabled" else "normal", zoom, **size)
        self.board.pack(fill="both", expand=True, padx=look.px(self, look.Backing.INSET), pady=look.px(self, look.Backing.INSET))
        self.history = undo.UndoManager(self, bind_keys=False) if history is None else history
        self._own_history = self.history if history is None else None
        self.popup = navigation.PopupMenu(self.board)
        self._kept = self._graph.snapshot()
        self._watch(self._graph)
        self.bind("<Destroy>", self._gone, add="+")
        for sequence in ("<FocusIn>", "<FocusOut>"):
            self.board.listen(sequence, lambda _event: self._paint_edge())
        if variable is not None:
            self._from_variable()
            look.trace(self, variable, self._from_variable)
        look.follow(self, self._restyle)
        self._restyle()

    # -- checks

    @staticmethod
    def _check_zoom(zoom: Any) -> float:
        value = ctl.number(zoom, "zoom")
        if not SMALLEST <= value <= LARGEST:
            raise ValueError(f"zoom must be from {SMALLEST} to {LARGEST:g}, not {zoom!r}")
        return value

    @staticmethod
    def _check_flag(value: Any, name: str) -> bool:
        if not isinstance(value, bool):
            raise ValueError(f"{name} must be True or False, not {value!r}")
        return value

    @staticmethod
    def _check_graph(graph: Any) -> NodeGraph:
        if not isinstance(graph, NodeGraph):
            raise ValueError(f"graph must be a NodeGraph, not {graph!r:.80}")
        return graph

    @staticmethod
    def _check_menu(menu: Any) -> Any:
        if menu is None or callable(menu):
            return menu
        if not isinstance(menu, (list, tuple)):
            raise ValueError(f"menu must be a list of items, a function or None, not {menu!r:.80}")
        return navigation.menu_items(menu)

    @staticmethod
    def _check_colours(master: tk.Misc, colours: Any) -> dict[str, str]:
        if colours is None:
            return {}
        if not isinstance(colours, Mapping):
            raise ValueError(f"colours must be a dict from types to colours, not {colours!r:.80}")
        for name, colour in colours.items():
            if colour not in look.TOKENS:
                try:
                    master.winfo_rgb(colour)
                except tk.TclError:
                    raise ValueError(f"colours[{name!r}] must be a name of the palette or a colour, not {colour!r:.80}") from None
        return dict(colours)

    # -- the graph

    @property
    def graph(self) -> NodeGraph:
        """The graph that is shown. The program may change it at any time; another graph clears the undo steps, but not
        those in a ``history`` of the program: it may hold other work, and its steps go on changing the old graph."""
        return self._graph

    @graph.setter
    def graph(self, graph: NodeGraph) -> None:
        self._check_graph(graph)
        if graph is self._graph:
            return
        self.board.cancel()
        self._unwatch()
        self._graph = graph
        self._watch(graph)
        self._kept = graph.snapshot()
        self.board.origin = None
        if self.history is self._own_history:
            self.history.clear()
        self.board.invalidate()
        self.choose((), ())

    def _watch(self, graph: NodeGraph) -> None:
        graph.watch(self._graph_changed)
        graph._taken_back.append(self._batch_failed)

    def _unwatch(self) -> None:
        self._graph.unwatch(self._graph_changed)
        if self._batch_failed in self._graph._taken_back:
            self._graph._taken_back.remove(self._batch_failed)

    def _batch_failed(self) -> None:
        """The graph is as it was before the batch, but the batch may have chosen or shown what is gone again."""
        if not look.alive(self):  # on_select of another editor destroyed this one
            return
        self.board.cancel()
        self.board.hot = _Hit()
        self.board.invalidate()
        try:
            self.choose([key for key in self.chosen if key in self._graph], [link for link in self.chosen_links if link in self._graph._links])
        except Exception:  # noqa: BLE001 - a fault in on_select must not take the place of the error that ended the batch
            self._root().report_callback_exception(*sys.exc_info())

    def _graph_changed(self, change: GraphChange) -> None:
        """Whoever changed the graph: remember the step, keep the selection to what is there, and tell."""
        graph, before, name = self._graph, self._kept, change.name
        after = self._kept = graph.snapshot()
        chosen, self._next = self._next, None
        merge, self._merge = self._merge, None
        self.board.cancel()
        self.board.hot = _Hit()
        self.board.invalidate()
        self.last_change = change
        if change.kind in ("undo", "redo"):
            if change.added:
                chosen = tuple(node.id for node in change.added)
        elif not difference(before, after, change.kind, name).empty:  # a watcher may have made this change within the one before
            self.history.record(name, lambda: graph.restore(before, "undo", name), lambda: graph.restore(after, "redo", name), merge)
        if look.alive(self):
            links = [link for link in self.chosen_links if link in after[1]]
            self.choose(chosen if chosen is not None else [key for key in self.chosen if key in graph], () if chosen else links)
        if look.alive(self):
            self.event_generate("<<GraphChanged>>")

    def _edit(self, kind: str, name: str, act: Callable[[NodeGraph], Any], choose: Iterable[str] | None = None, merge: Any = None) -> bool:
        """A change by the user: try it on a copy, ask ``on_change``, then make it. False when it did not come to that."""
        if self.state != "normal":
            return False
        self.board.cancel()
        graph, revision, trial = self._graph, self._graph.revision, self._graph.copy()
        try:
            act(trial)
        except ValueError as error:
            self.say(str(error))
            return False
        after = trial.snapshot()
        change = difference(graph.snapshot(), after, kind, name)
        if change.empty:
            return False
        answer = self.on_change(change) if self.on_change is not None else None
        if not look.alive(self) or self._graph is not graph or graph.revision != revision:  # the callback changed the graph itself
            return False
        if answer is False or isinstance(answer, str):
            self.say(answer or "This change is not allowed")
            return False
        self._next, self._merge = None if choose is None else tuple(choose), merge
        graph.restore(after, kind, name)
        return True

    def undo(self) -> bool:
        """Take the last change back; False when there is none."""
        return self.state == "normal" and self.history.undo()

    def redo(self) -> bool:
        return self.state == "normal" and self.history.redo()

    # -- the selection

    def choose(self, nodes: Iterable[str], links: Iterable[Link] = (), current: str | None = None) -> None:
        """Choose exactly these. ``current`` is the node that the keys go on from; without one it stays or is any of them."""
        chosen, chosen_links = frozenset(nodes), frozenset(links)
        if current not in chosen:
            current = self._current if self._current in chosen else next((key for key in reversed(self._graph._nodes) if key in chosen), None)
        same = (chosen, chosen_links) == (self.chosen, self.chosen_links)
        if same and current == self._current:
            return
        self.chosen, self.chosen_links, self._current = chosen, chosen_links, current
        self.board.invalidate()
        if self.variable is not None and str(self.variable.get()) != (current or ""):
            self.variable.set(current or "")
        if same or not look.alive(self) or self.chosen != chosen:  # a trace of the program chose something else
            return
        if self.on_select is not None:
            self.on_select([self._graph.node(key) for key in self.selection])
        if look.alive(self):
            self.event_generate("<<NodeSelected>>")

    @property
    def selection(self) -> list[str]:
        """The ids of the chosen nodes, in the order of the graph."""
        return [key for key in self._graph._nodes if key in self.chosen]

    @selection.setter
    def selection(self, nodes: Iterable[str]) -> None:
        if isinstance(nodes, str):
            raise ValueError(f"selection must be a list of ids, not {nodes!r:.80}")
        self.choose([self._graph.node(key).id for key in nodes])

    @property
    def selected_links(self) -> list[Link]:
        return [link for link in self._graph._links if link in self.chosen_links]

    @selected_links.setter
    def selected_links(self, links: Iterable[Link]) -> None:
        links = list(links)
        for link in links:
            if link not in self._graph._links:
                raise ValueError(f"there is no link {link!r:.200}")
        self.choose(self.chosen, links)

    @property
    def current(self) -> str | None:
        """The id of the node that the keys go on from, or None. Setting it chooses the node and scrolls to it."""
        return self._current

    @current.setter
    def current(self, key: str | None) -> None:
        if key is not None:
            self.see(key)
        self.choose(() if key is None else (key,), (), key)

    def _from_variable(self) -> None:
        assert self.variable is not None
        text = str(self.variable.get())
        if text != (self._current or ""):
            key = text if text in self._graph else None
            if key is None:
                self.choose((), ())
            else:
                self.current = key

    def select_all(self) -> None:
        self.choose(self._graph._nodes, ())

    def go(self, across: int, down: int, add: bool = False) -> None:
        """To the nearest node in a direction; without a current node, to the one in the middle of the view. Nodes that lie on
        top of each other come one after the other, in the order of the graph."""
        areas = {key: ((left + right) / 2, (top + bottom) / 2) for key, left, top, right, bottom in self.board.shape.areas}
        if self._current is None:
            width, height = self.board.view_size()
            x, y = self.board.to_graph(width / 2, height / 2)
            found = min(areas, key=lambda key: math.hypot(areas[key][0] - x, areas[key][1] - y), default=None)
        else:
            x, y = areas[self._current]
            forward, pile = (across, down) > (0, 0), _pile(areas, self._current)
            after = pile.index(self._current) + (1 if forward else -1)
            ahead = {}
            for key, place in areas.items():
                along = (place[0] - x) * across + (place[1] - y) * down
                aside = abs((place[0] - x) * down) + abs((place[1] - y) * across)
                if along > 1:
                    ahead[key] = along + 2 * aside
            found = min(ahead, key=ahead.__getitem__, default=None)
            if 0 <= after < len(pile):
                found = pile[after]
            elif found is not None:
                found = _pile(areas, found)[0 if forward else -1]
        if found is not None:
            self.see(found)
            self.choose(self.chosen | {found} if add else (found,), self.chosen_links if add else (), found)

    def go_to_end(self, index: int) -> None:
        """To the first node (0) or the last one (-1), from left to right."""
        nodes = sorted(self._graph.nodes, key=lambda node: (node.x, node.y))
        if nodes:
            self.current = nodes[index].id

    def open_current(self) -> None:
        if self._current is not None and self.on_open is not None:
            self.on_open(self._graph.node(self._current))

    # -- what the user does

    def snapped(self, x: float, y: float) -> Place:
        """The place on the grid nearest to this one, or the same place while ``snap`` is off."""
        if self._snap:
            size = self._grid_size
            x, y = round(x / size) * size, round(y / size) * size
        return max(-FAR, min(FAR, x)), max(-FAR, min(FAR, y))

    def move_nodes(self, keys: Iterable[str], across: float, down: float, merge: Any = None) -> bool:
        """Move nodes by a distance, as the user does."""
        nodes = [self._graph.node(key) for key in keys]
        places = {node.id: (node.x + across, node.y + down) for node in nodes}
        name = f"Move {nodes[0].title}" if len(nodes) == 1 else f"Move {len(nodes)} nodes"
        return self._edit("move", name, lambda trial: trial.move(places), merge=merge)

    def nudge(self, across: int, down: int) -> None:
        """Move the chosen nodes by steps of the grid; the current one lands on a line of it while ``snap`` is on."""
        if self._current is None:
            return
        node, size = self._graph.node(self._current), self._grid_size
        x, y = node.x + across * size, node.y + down * size
        if self._snap:  # to the next line, not beyond it
            x = (math.floor(node.x / size) + across if across > 0 else math.ceil(node.x / size) + across) * size if across else node.x
            y = (math.floor(node.y / size) + down if down > 0 else math.ceil(node.y / size) + down) * size if down else node.y
        if self.move_nodes(self.selection, x - node.x, y - node.y, ("move", id(self), self.chosen)) and look.alive(self) and self._current is not None:
            self.see(self._current)

    def drop_link(self, grab: _Grab, board: _Board) -> None:
        """The loose end of a link was let go."""
        old = grab.link
        if grab.over is None:
            if grab.reason:
                self.say(grab.reason)
            elif old is not None:
                self.unlink([old])
            return
        reason, new = board.reason(grab, grab.over), board.joined(grab, grab.over)
        if new == old:
            return
        if reason:
            self.say(reason)
            return

        def act(trial: NodeGraph) -> None:
            if old is not None:
                trial.disconnect(old)
            trial.connect(new.source, new.output, new.target, new.input)

        self._edit("link" if old is None else "relink", "Link" if old is None else "Move a link", act)

    def unlink(self, links: Iterable[Link]) -> bool:
        links = list(links)

        def act(trial: NodeGraph) -> None:
            for link in links:
                trial.disconnect(link)

        return self._edit("unlink", "Remove a link" if len(links) == 1 else "Remove links", act)

    def delete_selection(self) -> bool:
        """Delete the chosen nodes and links."""
        return self._delete("remove", "Delete")

    def _delete(self, kind: str, word: str) -> bool:
        nodes, links = self.selection, self.selected_links

        def act(trial: NodeGraph) -> None:
            for link in links:
                trial.disconnect(link)
            for key in nodes:
                trial.remove(key)

        what = self._graph.node(nodes[0]).title if len(nodes) == 1 else f"{len(nodes)} nodes" if nodes else "a link" if len(links) == 1 else "links"
        return self._edit(kind, f"{word} {what}", act, choose=())

    def insert(self, node: Node, x: float | None = None, y: float | None = None) -> str | None:
        """Add a node as the user does: at a place of the graph (or in the middle of the view, a step further when a
        node is there), on the grid, with a new id when its own is taken, and chosen. Its id comes back, or None when the change
        was refused."""
        if not isinstance(node, Node):
            raise ValueError(f"node must be a Node, not {node!r:.80}")
        steps = [self._grid_size if value is None else 0 for value in (x, y)]
        if x is None or y is None:
            self.board._settle()
            (width, height), size = self.board.view_size(), node_size(node)
            middle = self.board.to_graph(width / 2, height / 2)
            x, y = middle[0] - size[0] / 2 if x is None else x, middle[1] - size[1] / 2 if y is None else y
        place = self.snapped(ctl.number(x, "x"), ctl.number(y, "y"))
        taken = {(other.x, other.y) for other in self._graph.nodes} if any(steps) else set()
        while place in taken:  # one more step for each node that was put there before
            further = self.snapped(place[0] + steps[0], place[1] + steps[1])
            if further == place:  # the end of the graph
                break
            place = further
        made = dataclasses.replace(node, id=self._graph.new_id(node.id), x=place[0], y=place[1])
        return made.id if self._edit("add", f"Add {made.title}", lambda trial: trial.add(made), choose=(made.id,)) else None

    def _part(self) -> NodeGraph:
        """The chosen nodes and the links between them."""
        links = [link for link in self._graph.links if link.source in self.chosen and link.target in self.chosen]
        return NodeGraph([self._graph.node(key) for key in self.selection], links, self._graph.cycles, self._graph.casts)

    def _add_part(self, part: NodeGraph, kind: str, across: float, down: float) -> bool:
        """Add a copy of another graph, moved by a distance and with ids of its own."""
        ids: dict[str, str] = {}

        def act(trial: NodeGraph) -> None:
            for node in part.nodes:
                ids[node.id] = trial.new_id(node.id)
                trial.add(dataclasses.replace(node, id=ids[node.id], x=node.x + across, y=node.y + down))
            trial._load([Link(ids[link.source], link.output, ids[link.target], link.input) for link in part.links], lambda _index, problem: problem)

        self.board.cancel()
        count = len(part)
        what = part.nodes[0].title if count == 1 else f"{count} nodes"
        # the ids are known only once the trial has run, which is before the change is made
        done = self._edit(kind, f"{kind.capitalize()} {what}", act, choose=_Later(ids))
        if done and look.alive(self) and self._current is not None:
            self.see(self._current)
        return done

    def copy(self) -> bool:
        """Put the chosen nodes, with the links between them, on the clipboard as text."""
        if not self.chosen or not self.enabled:
            return False
        self.clipboard_clear()
        self.clipboard_append(json.dumps({CLIP: self._part().to_dict()}))
        self._pasted = "", 0
        return True

    def cut(self) -> bool:
        return self.state == "normal" and self.copy() and self._delete("cut", "Cut")

    def paste(self, x: float | None = None, y: float | None = None) -> bool:
        """Add the nodes on the clipboard: with their left top at a place of the graph, or a step of the grid beside where
        they came from (in the middle of the view when that is out of sight)."""
        if self.state != "normal":
            return False
        try:
            text = self.clipboard_get()
            if len(text) > MAX_CLIP:
                raise ValueError("too long")
            data = json.loads(text)
            part = NodeGraph.from_dict(data[CLIP] if isinstance(data, dict) else None, self._graph.cycles, self._graph.casts)
            if not len(part):
                raise ValueError("no nodes")
        except (tk.TclError, ValueError, KeyError, RecursionError):
            self.say("The clipboard holds no nodes")
            return False
        bounds = _Shape(part).bounds
        assert bounds is not None
        count = self._pasted[1] + 1 if self._pasted[0] == text else 1
        step = self._grid_size * count
        across, down = float(step), float(step)
        view = self.board.visible()
        if x is not None and y is not None:
            place = self.snapped(x, y)
            across, down = place[0] - bounds[0], place[1] - bounds[1]
        elif bounds[0] + across > view[2] or bounds[2] + across < view[0] or bounds[1] + down > view[3] or bounds[3] + down < view[1]:
            place = self.snapped((view[0] + view[2] - bounds[2] + bounds[0]) / 2, (view[1] + view[3] - bounds[3] + bounds[1]) / 2)
            across, down = place[0] - bounds[0], place[1] - bounds[1]
        done = self._add_part(part, "paste", _whole(across), _whole(down))
        if done:
            self._pasted = text, count
        return done

    def duplicate(self) -> bool:
        """Copies of the chosen nodes beside them, without the clipboard."""
        return bool(self.chosen) and self._add_part(self._part(), "duplicate", self._grid_size, self._grid_size)

    def arrange(self) -> bool:
        """Put all nodes in order from left to right (see ``layered``) and show everything."""
        bounds = self.board.shape.bounds
        if bounds is None:
            return False
        places = {key: self.snapped(bounds[0] + x, bounds[1] + y) for key, (x, y) in layered(self._graph).items()}
        done = self._edit("arrange", "Arrange", lambda trial: trial.move(places))
        if done and look.alive(self):
            self.fit()
        return done

    def start_link(self) -> None:
        """Make a link with the keys, from the current node."""
        if self.state != "normal":
            return
        if self._current is None:
            self.say("Choose a node first")
        else:
            self.board.aim(self._current)

    # -- the menu

    @property
    def menu(self) -> Any:
        return self._menu

    @menu.setter
    def menu(self, menu: Any) -> None:
        self._menu = self._check_menu(menu)

    def open_menu(self, x: float | None = None, y: float | None = None) -> None:
        """Open the menu at a place in the view, or at the current node or the middle. The items of the program come first."""
        if not self.enabled:
            return
        self.board._settle()
        keys = x is None or y is None
        if x is None or y is None:
            width, height = self.board.view_size()
            x, y = width / 2, height / 2
            if self._current is not None:
                left, top, _right, bottom = self.node_area(self._current)
                x, y = max(0, min(width - 10, left + 10)), max(0, min(height - 10, bottom if bottom < height else top))
        place = self.board.to_graph(x, y)
        change = self.state == "normal"
        own = list((self._menu(*place) if callable(self._menu) else self._menu) or ()) if change else []
        own = ["-" if item is None else item for item in own]
        if not look.alive(self):
            return
        some = bool(self.chosen)
        items: list[Any] = [*own, "-"] if own else []
        if some or self.chosen_links:
            items += [navigation.MenuItem("Cut", self.cut, "", "Ctrl+X", enabled=change and some),
                      navigation.MenuItem("Copy", self.copy, "copy", "Ctrl+C", enabled=some),
                      navigation.MenuItem("Duplicate", self.duplicate, "", "Ctrl+D", enabled=change and some)]
        items.append(navigation.MenuItem("Paste", lambda: self.paste(*place), "", "Ctrl+V", enabled=change))
        if some or self.chosen_links:
            items.append(navigation.MenuItem("Delete", self.delete_selection, "trash", "Del", enabled=change, danger=True))
        items += ["-", navigation.MenuItem("Select all", self.select_all, "", "Ctrl+A"), navigation.MenuItem("Arrange", self.arrange, enabled=change),
                  navigation.MenuItem("Show everything", self.fit, "fit", "F")]
        self.popup.items = items
        self.popup.open_at(self.board.winfo_rootx() + round(x), self.board.winfo_rooty() + round(y))
        if keys:
            self.popup.move(1)

    # -- the view

    @property
    def zoom(self) -> float:
        """1 is the actual size. Setting it keeps the middle of the view."""
        return self.board.zoom

    @zoom.setter
    def zoom(self, zoom: float) -> None:
        width, height = self.board.view_size()
        self.board.set_zoom(self._check_zoom(zoom), width / 2, height / 2)

    def zoom_by(self, steps: int, at: tuple[float, float] | None = None) -> None:
        """Zoom in, or out below zero, by steps of a quarter. ``at`` is the place in the view that stays where it is."""
        now = self.zoom
        wanted = now * STEP ** ctl.whole(steps, "steps", -100, 100)
        if now < 1 < wanted or wanted < 1 < now or abs(wanted - 1) < 0.02:
            wanted = 1.0
        width, height = self.board.view_size()
        self.board.set_zoom(wanted, *(at if at is not None else (width / 2, height / 2)))

    def fit(self) -> None:
        """Show everything, not larger than its actual size."""
        self.board.fit()

    @property
    def origin(self) -> Place:
        """The place of the graph at the left top of the view."""
        self.board._settle()
        return self.board.origin or (0, 0)

    @origin.setter
    def origin(self, place: Place) -> None:
        x, y = place
        self.board.look_at(ctl.number(x, "x"), ctl.number(y, "y"))

    def see(self, key: str) -> None:
        """Scroll as little as needed to show a node."""
        node = self._graph.node(key)
        wide, high = node_size(node)
        self.board.reveal((node.x, node.y, node.x + wide, node.y + high))

    def node_area(self, key: str) -> tuple[int, int, int, int]:
        """Left, top, right, bottom of a node on ``board``, which may lie outside the view."""
        node = self._graph.node(key)
        wide, high = node_size(node)
        self.board._settle()
        return (*self.board.to_view(node.x, node.y), *self.board.to_view(node.x + wide, node.y + high))

    def port_point(self, spot: Spot) -> tuple[int, int]:
        """The middle of a port on ``board``. A port is its node, ``in`` or ``out``, and its name."""
        self.board._settle()
        return self.board.to_view(*port_place(self._graph.node(spot[0]), spot[1], spot[2]))

    def link_point(self, link: Link, share: float = 0.5) -> tuple[int, int]:
        """A place on a link on ``board``, from 0 at its start to 1 at its end."""
        self.board._settle()
        x, y, across, down, bend = self.board.link_line(*self.board.shape.ends(link))
        points = _curve(across, down, bend)
        place = points[max(0, min(len(points) - 1, round(share * (len(points) - 1))))]
        return round(x + place[0]), round(y + place[1])

    def map_area(self) -> tuple[int, int, int, int] | None:
        """Left, top, right, bottom of the overview map on ``board``, or None while it is not shown."""
        return self.board.map_area()

    @property
    def snap(self) -> bool:
        """Whether nodes are put on the lines of the grid."""
        return self._snap

    @snap.setter
    def snap(self, snap: bool) -> None:
        self._snap = self._check_flag(snap, "snap")

    @property
    def grid_size(self) -> int:
        """The distance between the lines of the grid, in units."""
        return self._grid_size

    @grid_size.setter
    def grid_size(self, size: int) -> None:
        self._grid_size = ctl.whole(size, "grid_size", 1, 1000)
        self.board.invalidate()

    @property
    def show_grid(self) -> bool:
        return self._show_grid

    @show_grid.setter
    def show_grid(self, shown: bool) -> None:
        self._show_grid = self._check_flag(shown, "show_grid")
        self.board.invalidate()

    @property
    def overview(self) -> bool:
        """Whether the small map is shown, in a window that has room for it."""
        return self._overview

    @overview.setter
    def overview(self, shown: bool) -> None:
        self._overview = self._check_flag(shown, "overview")
        self.board.invalidate()

    def say(self, text: str, keep: bool = False) -> None:
        """Show some words at the bottom for a few seconds, or until the next ones with ``keep``."""
        if self._job_notice is not None:
            look.cancel_later(self, self._job_notice)
            self._job_notice = None
        self.notice = str(text)
        self.board.invalidate()
        if text and not keep:
            self._job_notice = look.later(self, self._quiet, NOTICE_MS)

    def _quiet(self) -> None:
        self._job_notice = None
        self.notice = ""
        self.board.invalidate()

    # -- appearance and life

    def focus_set(self) -> None:
        self.board.focus_set()

    def _paint_edge(self) -> None:
        palette = look.colours(self)
        self.backing.paint(self.board.backdrop(), *look.field_edge(self, palette, self.board._focused and self.enabled))

    def _restyle(self) -> None:
        tk.Frame.configure(self, background=look.behind(self))
        self._paint_edge()
        self.board.invalidate()

    def _apply_enabled(self) -> None:
        self.board.cancel()
        self.popup.close()
        self.board.set_enabled(self.enabled)
        self._restyle()

    def _gone(self, event: tk.Event) -> None:
        if event.widget is self:
            self._unwatch()
            if self._job_notice is not None:
                look.cancel_later(self, self._job_notice)
                self._job_notice = None


def _pile(middles: Mapping[str, Place], key: str) -> list[str]:
    """The node and those whose middle is at the same place, in the order of the graph."""
    x, y = middles[key]
    return [other for other, place in middles.items() if abs(place[0] - x) <= 1 and abs(place[1] - y) <= 1]


class _Later:
    """The values of a dict that is filled before it is read."""

    def __init__(self, ids: dict[str, str]) -> None:
        self.ids = ids

    def __iter__(self) -> Iterator[str]:
        return iter(self.ids.values())


def _whole(value: float) -> float:
    """An int where that is the same number, so that places stay short in a file."""
    return int(value) if value == int(value) else value


__all__ = ["GraphChange", "Link", "LinkError", "Node", "NodeEditor", "NodeGraph", "Port", "difference", "layered", "node_size", "port_place"]
