"""Dockable panels around a central area, as in Qt, Delphi and Visual Studio. Standard library only.

    area = DockArea(window)
    area.pack(fill="both", expand=True)
    tk.Text(area.central).pack(fill="both", expand=True)
    area.add("files", "Files", build_file_tree, side="left", icon="folder")      # build_file_tree(parent) fills the panel
    area.add("output", "Output", OutputView, side="bottom")                      # so does a widget class
    area.add("errors", "Problems", ErrorView, side="tabs", beside="output")      # shares the place of Output
    area.float("files")
    saved = json.dumps(area.layout())
    area.restore(json.loads(saved))

A panel is docked, floating, auto-hidden or hidden (``area.mode(key)``). Drag its title or its tab: guides appear at the
sides of the area and on the panel under the pointer, a box shows where the panel will land, and anywhere else it
becomes a window of its own. Escape cancels a drag. A double click on a title floats the panel or docks it again.
The menu of the title (the button with the dots, a right click, or Enter when the title has the keyboard) offers every
one of these moves. With the keyboard on a title, Left and Right change the tab, Shift+Left and Shift+Right move it,
Ctrl+arrows resize the panel and Delete closes it. F6 and Shift+F6 go to the next and the previous panel.

How a panel becomes a window: a Tk widget cannot get another parent, but ``wm manage`` turns a classic frame into a
window and ``wm forget`` turns it back, with everything inside alive. A Text keeps its text, cursor and undo and a
Treeview its selection and its open rows, because they are the same widgets all the time. Tried under openbox, three things
had to be added. The new window has to be withdrawn, given its geometry and shown again, or the window manager puts it
where it likes. The keyboard has to be moved to the main window before ``wm forget``, or it can be lost with the window
that goes. And widgets with binding tags of their own still name the main window, so the tags are corrected at each change.
The main window stays among the tags of a floating panel, so the shortcuts of the program keep working there.

A panel keeps its place in the layout while it floats, hides or folds away, and returns to that place.
"""

from __future__ import annotations

import contextlib
import copy
import math
import re
import tkinter as tk
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any

from . import ctl as ctl
from . import icons as icons
from . import look as look
from . import overlay as overlay
from . import paint as paint
from . import tooltip as tooltip
from .navigation import MenuItem, PopupMenu
from .overlay import FlatButton
from .settings import clamp_window

CENTRAL = "central"  # the name of the central area where a panel's key is expected
EDGES = ("left", "right", "top", "bottom")
SIDES = (*EDGES, "tabs")
MODES = ("docked", "floating", "auto", "hidden")
LAYOUT_VERSION = 1
DRAG_DISTANCE = 6
DEEPEST = 40  # a saved layout nested deeper than this is damaged
HEADER, STRIP, GAP, GUIDE = 32, 30, 8, 34  # design pixels
SLIDE_MS = 14
STEP = 24  # how far Ctrl+arrow moves a splitter

Box = tuple[int, int, int, int]  # left, top, width, height


# -- sizes ---------------------------------------------------------------------------------------------------------------


def share_out(wanted: Sequence[float], least: Sequence[int], room: int, central: int = -1) -> list[int]:
    """Sizes that add up to ``room``. With a ``central`` index the others get what they want and that one the rest, but
    never less than its minimum while there is room for it. Without one, ``wanted`` are shares of the room."""
    room, count = max(0, room), len(wanted)
    if central >= 0:
        others = [index for index in range(count) if index != central]
        sizes = [0.0 if index == central else max(float(least[index]), wanted[index]) for index in range(count)]
        spare, low = max(0, room - least[central]), sum(least[index] for index in others)
        total = sum(sizes)
        if total > spare:
            for index in others:
                sizes[index] = (least[index] + (sizes[index] - least[index]) * (spare - low) / (total - low) if low <= spare
                                else least[index] * spare / low)
        result = [int(size) for size in sizes]
        result[central] = room - sum(result)
        return result
    if sum(least) > room:
        sizes = [low * room / sum(least) for low in least]
    else:
        sizes, free, left = [0.0] * count, list(range(count)), float(room)
        while free:  # those below their minimum get it, the rest share what is left
            total = sum(wanted[index] for index in free) or 1.0
            short = [index for index in free if wanted[index] / total * left < least[index]]
            for index in short or free:
                sizes[index] = float(least[index]) if short else wanted[index] / total * left
            if not short:
                break
            left -= sum(least[index] for index in short)
            free = [index for index in free if index not in short]
    result = [int(size) for size in sizes]
    if result:
        result[-1] += room - sum(result)
    return result


def cap_widths(widths: Sequence[int], room: int, floor: int) -> list[int]:
    """The widths with the longest ones cut until they fit in ``room``, but not below ``floor``."""
    left, waiting = room, sorted(widths)
    while waiting:
        cap = left // len(waiting)
        if waiting[0] > cap:
            return [min(width, max(floor, cap)) for width in widths]
        left -= waiting.pop(0)
    return list(widths)


# -- the layout tree -----------------------------------------------------------------------------------------------------


@dataclass(eq=False)
class _Centre:
    """The leaf of the central area."""


@dataclass(eq=False)
class _Group:
    """Panels that share a place as tabs. Those that float or are hidden stay in it, to come back to it."""

    names: list[str]
    active: str = ""

    def shown(self, docked: set[str]) -> list[str]:
        return [name for name in self.names if name in docked]

    def front(self, docked: set[str]) -> str:
        """The panel whose contents show."""
        shown = self.shown(docked)
        if self.active in shown or not shown:
            return self.active if shown else ""
        at = self.names.index(self.active) if self.active in self.names else 0
        return next((name for name in self.names[at:] if name in shown), shown[-1])


@dataclass(eq=False)
class _Slot:
    """One part of a split. ``share`` is its part of the room (of what the central area leaves over there); ``pixels``
    is what it asks for before it was ever laid out."""

    node: Any
    share: float = 1.0
    pixels: int = 0


@dataclass(eq=False)
class _Split:
    flat: bool  # side by side
    slots: list[_Slot] = field(default_factory=list)


@dataclass(eq=False)
class _Cut:
    """A splitter: between which slots it lies, and all sizes at that moment."""

    split: _Split
    before: int
    after: int
    box: Box
    sizes: dict[int, int]
    least: dict[int, int]


@dataclass(eq=False)
class _Plan:
    groups: dict[_Group, Box] = field(default_factory=dict)
    central: Box = (0, 0, 0, 0)
    cuts: list[_Cut] = field(default_factory=list)


Least = Callable[[Any], tuple[int, int]]


class _Tree:
    """Where every panel belongs. It knows names and numbers, no widgets."""

    def __init__(self) -> None:
        self.root: Any = _Centre()

    # -- finding

    def path(self, wanted: Callable[[Any], bool]) -> list[tuple[_Split, int]] | None:
        """The way from the root to the leaf: each split and the slot to take. None when there is no such leaf."""
        def search(node: Any) -> list[tuple[_Split, int]] | None:
            if isinstance(node, _Split):
                for index, slot in enumerate(node.slots):
                    found = search(slot.node)
                    if found is not None:
                        return [(node, index), *found]
                return None
            return [] if wanted(node) else None

        return search(self.root)

    def way_to(self, name: str) -> list[tuple[_Split, int]]:
        found = self.path(lambda node: isinstance(node, _Centre) if name == CENTRAL else isinstance(node, _Group) and name in node.names)
        if found is None:
            raise KeyError(name)
        return found

    def leaf(self, name: str) -> Any:
        way = self.way_to(name)
        return way[-1][0].slots[way[-1][1]].node if way else self.root

    def groups(self) -> list[_Group]:
        """The groups from left to right and from top to bottom."""
        found: list[_Group] = []

        def visit(node: Any) -> None:
            if isinstance(node, _Group):
                found.append(node)
            elif isinstance(node, _Split):
                for slot in node.slots:
                    visit(slot.node)

        visit(self.root)
        return found

    def names(self) -> list[str]:
        return [name for group in self.groups() for name in group.names]

    @staticmethod
    def holds_centre(node: Any) -> bool:
        return isinstance(node, _Centre) or isinstance(node, _Split) and any(_Tree.holds_centre(slot.node) for slot in node.slots)

    def _centre_slot(self, split: _Split) -> int:
        return next((index for index, slot in enumerate(split.slots) if self.holds_centre(slot.node)), -1)

    def side_of(self, name: str) -> str:
        """The side of the central area at which a panel lies."""
        for (split, here), (_same, centre) in zip(self.way_to(name), self.way_to(CENTRAL)):
            if here != centre:
                return ("left" if split.flat else "top") if here < centre else ("right" if split.flat else "bottom")
        raise KeyError(name)

    # -- changing

    def _replace(self, way: list[tuple[_Split, int]], node: Any) -> None:
        if way:
            way[-1][0].slots[way[-1][1]].node = node
        else:
            self.root = node

    def remove(self, name: str) -> None:
        """Take a panel out; the splits that are left with one part go too."""
        if name not in self.names():
            return
        way = self.way_to(name)
        group = self.leaf(name)
        at = group.names.index(name)
        group.names.remove(name)
        if group.names:
            if group.active == name:
                group.active = group.names[min(at, len(group.names) - 1)]
            return
        split, index = way.pop()
        del split.slots[index]
        if len(split.slots) == 1:
            rest = split.slots[0].node
            self._replace(way, rest)
            if way and isinstance(rest, _Split) and rest.flat == way[-1][0].flat:
                self._merge(*way[-1], rest)

    def _merge(self, outer: _Split, index: int, inner: _Split) -> None:
        """A split in a split of the same direction becomes part of it."""
        slot = outer.slots[index]
        if self.holds_centre(inner):
            whole = max(0.05, 1 - sum(other.share for other in outer.slots if other is not slot))
        else:
            whole = slot.share / (sum(part.share for part in inner.slots) or 1.0)
        for part in inner.slots:
            part.share *= whole
        outer.slots[index:index + 1] = inner.slots

    def dock_edge(self, name: str, side: str, pixels: int) -> None:
        """Along the whole of one side of the area."""
        self.remove(name)
        flat, slot = side in ("left", "right"), _Slot(_Group([name], name), pixels=pixels)
        if not isinstance(self.root, _Split) or self.root.flat != flat:
            self.root = _Split(flat, [_Slot(self.root)])
        self.root.slots.insert(0 if side in ("left", "top") else len(self.root.slots), slot)

    def dock_beside(self, name: str, side: str, other: str, pixels: int) -> None:
        """At a side of another panel (half of its place) or of the central area, or in the tabs of a panel."""
        if side == "tabs":
            group = self.leaf(other)
            if name not in group.names:
                self.remove(name)
                group.names.append(name)
            group.active = name
            return
        self.remove(name)
        way, leaf, flat = self.way_to(other), self.leaf(other), side in ("left", "right")
        slot, late = _Slot(_Group([name], name)), side in ("right", "bottom")
        if way and way[-1][0].flat == flat:
            split, index = way[-1]
            near = split.slots[index]
            if isinstance(leaf, _Centre) or near.pixels:
                slot.pixels = pixels
            else:
                near.share = slot.share = near.share / 2
            split.slots.insert(index + late, slot)
            return
        if isinstance(leaf, _Centre):
            slot.pixels = pixels
        self._replace(way, _Split(flat, [_Slot(leaf), slot] if late else [slot, _Slot(leaf)]))

    def dock_default(self, name: str, side: str, pixels: int) -> None:
        """At a side of the area, in a row with the panels that are there already."""
        self.remove(name)
        flat, end = side in ("left", "right"), 0 if side in ("left", "top") else -1
        for split, index in self.way_to(CENTRAL):
            if split.flat != flat or index == (end if end == 0 else len(split.slots) - 1):
                continue
            edge, slot = split.slots[end], _Slot(_Group([name], name))
            if isinstance(edge.node, _Split):
                slot.share = sum(part.share for part in edge.node.slots) / len(edge.node.slots)
                edge.node.slots.append(slot)
            else:
                edge.node = _Split(not flat, [_Slot(edge.node), slot])
            return
        self.dock_edge(name, side, pixels)

    # -- laying out

    def plan(self, box: Box, docked: set[str], least: Least, gap: int) -> _Plan:
        """The boxes of everything on show. ``least`` gives the smallest width and height of a leaf."""
        plan = _Plan()

        def shows(node: Any) -> bool:
            if isinstance(node, _Split):
                return any(shows(slot.node) for slot in node.slots)
            return isinstance(node, _Centre) or bool(node.shown(docked))

        def smallest(node: Any) -> tuple[int, int]:
            if not isinstance(node, _Split):
                return least(node)
            parts = [smallest(slot.node) for slot in node.slots if shows(slot.node)]
            wide, high, gaps = [part[0] for part in parts], [part[1] for part in parts], gap * (len(parts) - 1)
            return (sum(wide) + gaps, max(high)) if node.flat else (max(wide), sum(high) + gaps)

        def lay(node: Any, box: Box) -> None:
            if isinstance(node, _Centre):
                plan.central = box
                return
            if isinstance(node, _Group):
                plan.groups[node] = box
                return
            left, top, width, height = box
            seen = [index for index, slot in enumerate(node.slots) if shows(slot.node)]
            room = max(0, (width if node.flat else height) - gap * (len(seen) - 1))
            centre = self._centre_slot(node)
            for index in seen:
                slot = node.slots[index]
                if slot.pixels and room > 0:
                    slot.share, slot.pixels = min(0.9, slot.pixels / room), 0
            low = {index: smallest(node.slots[index].node)[0 if node.flat else 1] for index in seen}
            wanted = [node.slots[index].share * (room if centre >= 0 else 1) for index in seen]
            sizes = dict(zip(seen, share_out(wanted, list(low.values()), room, seen.index(centre) if centre >= 0 else -1)))
            at = left if node.flat else top
            for index, after in zip(seen, [*seen[1:], -1]):
                size = sizes[index]
                lay(node.slots[index].node, (at, top, size, height) if node.flat else (left, at, width, size))
                at += size
                if after >= 0:
                    bar = (at, top, gap, height) if node.flat else (left, at, width, gap)
                    plan.cuts.append(_Cut(node, index, after, bar, sizes, low))
                    at += gap

        if shows(self.root):
            lay(self.root, box)
        return plan

    def move_cut(self, cut: _Cut, distance: int) -> None:
        """Move a splitter from where it was when ``cut`` was made; both sides keep their minimum."""
        near, far = cut.sizes[cut.before], cut.sizes[cut.after]
        distance = max(min(0, cut.least[cut.before] - near), min(distance, max(0, far - cut.least[cut.after])))
        sizes = {**cut.sizes, cut.before: near + distance, cut.after: far - distance}
        room, centre = sum(sizes.values()) or 1, self._centre_slot(cut.split)
        whole = 1.0 if centre >= 0 else sum(cut.split.slots[index].share for index in sizes)
        for index, size in sizes.items():
            if index != centre:
                cut.split.slots[index].share = size / room * whole

    # -- saving

    def dump(self) -> dict[str, Any]:
        def part(node: Any) -> dict[str, Any]:
            if isinstance(node, _Centre):
                return {"type": "central"}
            if isinstance(node, _Group):
                return {"type": "tabs", "panels": list(node.names), "active": node.active}
            children = []
            for slot in node.slots:
                child = part(slot.node)
                if not self.holds_centre(node) or not self.holds_centre(slot.node):
                    child.update({"pixels": slot.pixels} if slot.pixels else {"share": round(slot.share, 5)})
                children.append(child)
            return {"type": "split", "direction": "horizontal" if node.flat else "vertical", "children": children}

        return part(self.root)

    @classmethod
    def load(cls, data: dict[str, Any], known: Sequence[str]) -> _Tree | None:
        """The tree that ``dump`` described with the ``known`` panels only, or None when it is damaged."""
        left, centres = set(known), 0

        def read(data: Any, depth: int) -> Any:
            nonlocal centres
            if not isinstance(data, dict) or depth > DEEPEST:
                return None
            kind = data.get("type")
            if kind == "central":
                centres += 1
                return _Centre()
            if kind == "tabs" and isinstance(data.get("panels"), list):
                names = []
                for name in data["panels"]:
                    if isinstance(name, str) and name in left:
                        left.discard(name)
                        names.append(name)
                return _Group(names, data["active"] if data.get("active") in names else names[0]) if names else None
            if kind != "split" or not isinstance(data.get("children"), list):
                return None
            split = _Split(data.get("direction") != "vertical")
            for child in data["children"]:
                node = read(child, depth + 1)
                if node is None:
                    continue
                slot = _Slot(node, _finite(child.get("share"), 0.001, 1000.0, 0.25), int(_finite(child.get("pixels"), 0, 100000, 0)))
                if isinstance(node, _Split) and node.flat == split.flat:
                    split.slots.append(slot)
                    tree._merge(split, len(split.slots) - 1, node)
                else:
                    split.slots.append(slot)
            return split if len(split.slots) > 1 else split.slots[0].node if split.slots else None

        tree = cls()
        root = read(data, 0)
        if centres != 1 or root is None:
            return None
        tree.root = root
        return tree


def _finite(value: Any, low: float, high: float, otherwise: float) -> float:
    """``value`` when it is a number from ``low`` to ``high``, else ``otherwise``."""
    good = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and low <= value <= high
    return value if good else otherwise


# -- the drawn parts ----------------------------------------------------------------------------------------------------


class _Header(ctl.Control):
    """The title of a panel, or the tabs of those that share a place, with the buttons for the menu, hiding and closing."""

    default_size = (100, HEADER)

    def __init__(self, master: tk.Misc, area: DockArea) -> None:
        self.area = area
        self.names: list[str] = []
        self.front = ""
        self.lit = False  # the keyboard is in the panel
        self._over = ""
        self._spots: list[tuple[int, int, str]] = []  # left, right, panel ("" for the list of all)
        self._shown: tuple[Any, ...] = ()
        super().__init__(master)
        super().configure(height=self.px(HEADER))
        self.menu = PopupMenu(self)
        self.buttons = {
            "more": FlatButton(self, icon="more", command=lambda: self.open_menu(self.front), size=24, icon_size=14),
            "pin": FlatButton(self, icon="pin", command=lambda: area._toggle_pin(self.front), size=24, icon_size=14),
            "close": FlatButton(self, icon="close", command=lambda: area.close(self.front), size=24, icon_size=14)}
        for name, button in self.buttons.items():
            button.configure(takefocus=0)  # the keys of the title and its menu do the same
            tooltip.Tooltip(button, lambda name=name: self._button_text(name))
        self.tip = tooltip.Tooltip(self, self._tip_text, area=self._tip_area)
        self.listen("<ButtonPress-1>", lambda event: area._press(self, self.at(event.x), event))
        self.listen("<Double-ButtonPress-1>", lambda event: area._press(self, self.at(event.x), event, twice=True))
        self.listen("<B1-Motion>", area._motion)
        self.listen("<ButtonRelease-1>", area._release)
        middle, right = (3, 2) if self.tk.call("tk", "windowingsystem") == "aqua" else (2, 3)
        self.listen(f"<ButtonRelease-{middle}>", lambda event: self._close_tab(self.at(event.x)))
        self.listen(f"<ButtonPress-{right}>", lambda event: self.open_menu(self.at(event.x) or self.front, event.x_root, event.y_root))
        self.listen("<Motion>", lambda event: self._hover(self.at(event.x)))
        self.listen("<Leave>", lambda _event: self._hover(""))
        for key, handler in {
            "<Left>": lambda: self._step(-1), "<Right>": lambda: self._step(1), "<Shift-Left>": lambda: area._shift_tab(self.front, -1),
            "<Shift-Right>": lambda: area._shift_tab(self.front, 1), "<Control-Left>": lambda: area.resize(self.front, -STEP, 0),
            "<Control-Right>": lambda: area.resize(self.front, STEP, 0), "<Control-Up>": lambda: area.resize(self.front, 0, -STEP),
            "<Control-Down>": lambda: area.resize(self.front, 0, STEP), "<Delete>": lambda: self._close_tab(self.front),
            "<Return>": self._menu_by_key, "<space>": self._menu_by_key, "<Down>": self._menu_by_key, "<Shift-F10>": self._menu_by_key,
        }.items():
            self.listen(key, lambda _event, handler=handler: (handler(), "break")[1])
        if self.tk.call("tk", "windowingsystem") == "x11":
            self.listen("<Menu>", lambda _event: (self._menu_by_key(), "break")[1])

    def show(self, names: list[str], front: str, lit: bool) -> None:
        """Draw again when something differs."""
        self.names, self.front, self.lit = names, front, lit
        area = self.area
        mode = area.mode(front)
        shown = (tuple((name, area._panels[name].caption, area._panels[name].icon) for name in names), front, lit, mode, area._panels[front].closable)
        if shown != self._shown:
            self._shown = shown
            self.buttons["pin"].icon = "pin_off" if mode == "auto" else "pin"
            self.buttons["pin"].invalidate()
            self.invalidate()

    def backdrop(self) -> str:
        palette = look.colours(self)
        if self._bar:  # Windows 95: the whole title is a bar, navy while the keyboard is in the panel
            return overlay.title_colours(self, palette, self.lit)[0]
        return palette["window" if self.classic else "surface"]

    @property
    def _bar(self) -> bool:
        """Whether the title is a bar in the colour of a title from side to side. In BeOS only the tab has that colour."""
        return paint.shape_of(self).name == "win95"

    def _take_focus(self, _event: tk.Event) -> None:
        """A click gives the keyboard to the panel, when the button is released."""

    def at(self, x: int) -> str:
        """The panel whose tab is at ``x``; "*" for the button that lists all of them."""
        return next((name for left, right, name in self._spots if left <= x < right), "")

    def _hover(self, name: str) -> None:
        if name != self._over:
            self._over = name
            self.invalidate()
            if name:
                self.tip.restart()
            else:
                self.tip.hide()

    def _caption(self, name: str) -> str:
        return self.area._panels[name].caption if name in self.area._panels else ""

    def _tip_text(self) -> str:
        """The whole title when it was cut."""
        spot = next(((left, right) for left, right, name in self._spots if name == self._over), None)
        if self._over == "*":
            return "All panels here"
        if spot is None or not self._caption(self._over):
            return ""
        room = spot[1] - spot[0] - self._side(self._over)
        return self._caption(self._over) if self._font(self._over).measure(self._caption(self._over)) > room else ""

    def _tip_area(self) -> Box:
        left, right = next(((left, right) for left, right, name in self._spots if name == self._over), (0, self.winfo_width()))
        return left, 0, right - left, self.winfo_height()

    def _button_text(self, name: str) -> str:
        if name == "pin":
            return "Keep open" if self.area.mode(self.front) == "auto" else "Auto-hide"
        return {"more": "Options", "close": "Close"}[name]

    def _step(self, step: int) -> None:
        if self.front in self.names:
            at = self.names.index(self.front) + step
            if 0 <= at < len(self.names):
                self.area._bring_front(self.names[at])

    def _close_tab(self, name: str) -> None:
        if name in self.area._panels and self.area._panels[name].closable:
            self.area.close(name)

    def _menu_by_key(self) -> None:
        self.open_menu(self.front)
        self.menu.move(1)

    def open_menu(self, name: str, x: int | None = None, y: int | None = None) -> None:
        """The menu of a panel, at a place on the screen or below its button."""
        if name == "*":
            self.menu.items = [MenuItem(self._caption(one)[:60] or one, lambda one=one: self.area.activate(one), checked=one == self.front) for one in self.names]
        elif name in self.area._panels:
            self.menu.items = self.area._menu_of(name)
        else:
            return
        button = self.buttons["more"]
        if x is None or y is None:
            x, y = button.winfo_rootx(), button.winfo_rooty() + button.winfo_height() + self.px(4)
        self.menu.open_at(x, y)

    # -- drawing

    def _font(self, name: str) -> Any:
        return self.font(0.95, "bold" if name == self.front else "normal")

    def _side(self, name: str) -> int:
        """The room in a tab that is not its text."""
        panel = self.area._panels.get(name)
        return 2 * self.px(8) + (self.px(16) + self.px(6) if panel is not None and panel.icon else 0)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self._spots = []
        panels = self.area._panels
        names = [name for name in self.names if name in panels]
        if not names or self.front not in panels:
            return
        room = self._place_buttons(width, height, panels[self.front].closable) - self.px(4)
        wide = [self._font(name).measure(panels[name].caption) + self._side(name) for name in names]
        floor, first = self.px(52), 0
        if len(names) > 1 and floor * len(names) > room:
            fits = max(1, (room - self.px(26)) // floor)
            first = max(0, min(names.index(self.front) - fits + 1, len(names) - fits))
            names, wide, room = names[first:first + fits], wide[first:first + fits], room - self.px(26)
            self._spots.append((room, room + self.px(26), "*"))
            if self._over == "*" and not self.classic:
                self.round_rect(room + 1, (height - self.px(24)) / 2, room + self.px(25), (height + self.px(24)) / 2, self.px(6), fill=palette["hover"])
            self.chevron(room + self.px(13), height / 2, overlay.title_colours(self, palette, self.lit)[1] if self._bar else palette["text_muted"])
        alone, left = len(self.names) == 1, self.px(2)
        for name, wanted in zip(names, cap_widths(wide, max(0, room - left), floor)):
            right = min(left + wanted, room)
            self._draw_tab(name, left, right, height, palette, alone)
            self._spots.append((left, right, name))
            left = right
        self.ring(0, 0, width, height, palette, self.px(6))

    def _draw_tab(self, name: str, left: int, right: int, height: int, palette: dict[str, str], alone: bool) -> None:
        panel, front = self.area._panels[name], name == self.front
        if not front and name == self._over and not self.classic:
            self.round_rect(left + 1, self.px(4), right - 1, height - self.px(4), self.px(6), fill=palette["hover"])
        ink, x = palette["text" if front or name == self._over else "text_muted"], left + self.px(8)
        glyph, mark = palette["accent"] if front and self.lit else palette["text_muted"], palette["accent" if self.lit else "text_muted"]
        if self.classic:
            fill, strong = overlay.title_colours(self, palette, self.lit)
            if self._bar:  # on the bar: the title in front in full, the others a little paler
                ink = strong if front or name == self._over else look.blend(self, strong, fill, 0.2)
            elif front:  # BeOS: the title in front is a tab, yellow while the keyboard is in the panel
                self.round_rect(left, self.px(3), right, height + self.px(4), self.px(6), fill=fill, corners="top", relief="raised")
                ink = strong
            glyph = mark = ink
        if panel.icon:
            size = self.px(16)
            if x + size <= right:
                self.stamp(icons.image(self, panel.icon, size, glyph), x, (height - size) / 2)
            x += size + self.px(6)
        font = self._font(name)
        self.create_text(x, height / 2, text=ctl.fit_text(font, panel.caption, right - x - (self.px(8) if not alone else 0)), anchor="w", font=font, fill=ink)
        if front and not alone and (self._bar or not self.classic):
            thick = self.px(2)
            self.create_rectangle(left + self.px(8), height - thick, right - self.px(8), height, width=0, fill=mark)

    def _place_buttons(self, width: int, height: int, closable: bool) -> int:
        """Put the buttons at the right and return where they begin. A narrow title keeps the menu, which has it all."""
        wanted = ["more"]
        if width >= self.px(130):
            wanted += ["pin"] if self.area.mode(self.front) != "floating" else []
            wanted += ["close"] if closable else []
        x, size = width - self.px(2), self.px(24)
        kind = "soft" if self._bar else "ghost"  # on the bar of Windows 95 they are small raised buttons
        for name in ("close", "pin", "more"):
            if self.buttons[name].kind != kind:
                self.buttons[name].kind = kind
                self.buttons[name].invalidate()
            if name in wanted:
                x -= size
                self.buttons[name].place(x=x, y=(height - size) // 2, width=size, height=size)
            else:
                self.buttons[name].place_forget()
        return x


class _Strip(ctl.Control):
    """The tabs of the auto-hidden panels at one side. A tab opens its panel when it is clicked or gets the keyboard."""

    default_size = (STRIP, STRIP)

    def __init__(self, area: DockArea, side: str) -> None:
        self.area, self.side = area, side
        self.names: list[str] = []
        self.current = ""
        self._over = ""
        self._spots: list[tuple[int, int, str]] = []
        super().__init__(area)
        self.menu = PopupMenu(self)
        self.listen("<ButtonPress-1>", lambda event: self._click(self.at(event)))
        self.listen("<ButtonPress-2>" if self.tk.call("tk", "windowingsystem") == "aqua" else "<ButtonPress-3>",
                    lambda event: self._open_menu(self.at(event), event.x_root, event.y_root))
        self.listen("<Motion>", lambda event: self._hover(self.at(event)))
        self.listen("<Leave>", lambda _event: self._hover(""))
        for key, step in (("<Left>", -1), ("<Up>", -1), ("<Right>", 1), ("<Down>", 1)):
            self.listen(key, lambda _event, step=step: self._step(step))
        for key in ("<Return>", "<space>"):
            self.listen(key, lambda _event: self._enter())
        self.listen("<Shift-F10>", lambda _event: self._menu_by_key())
        if self.tk.call("tk", "windowingsystem") == "x11":
            self.listen("<Menu>", lambda _event: self._menu_by_key())

    @property
    def upright(self) -> bool:
        return self.side in ("left", "right")

    def show(self, names: list[str]) -> None:
        self.names = names
        if self.current not in names:
            self.current = names[0] if names else ""
        self.invalidate()

    def at(self, event: tk.Event) -> str:
        along = event.y if self.upright else event.x
        return next((name for low, high, name in self._spots if low <= along < high), "")

    def _take_focus(self, _event: tk.Event) -> None:
        """A click gives the keyboard to the panel."""

    def _focus(self, focused: bool) -> None:
        super()._focus(focused)
        if focused and self.current:
            self.area._slide_out(self.current)

    def _hover(self, name: str) -> None:
        if name != self._over:
            self._over = name
            self.invalidate()

    def _click(self, name: str) -> None:
        if name:
            self.current = name
            self.area._slide_in() if self.area._out == name else self.area.activate(name)

    def _step(self, step: int) -> str:
        if self.current in self.names:
            self.current = self.names[max(0, min(self.names.index(self.current) + step, len(self.names) - 1))]
            self.area._slide_out(self.current)
            self.invalidate()
        return "break"

    def _enter(self) -> str:
        if self.current:
            self.area.activate(self.current)
        return "break"

    def _menu_by_key(self) -> str:
        self._open_menu(self.current, self.winfo_rootx() + self.px(12), self.winfo_rooty() + self.px(12))
        self.menu.move(1)
        return "break"

    def _open_menu(self, name: str, x: int, y: int) -> None:
        if name:
            self.menu.items = self.area._menu_of(name)
            self.menu.open_at(x, y)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self._spots = []
        panels = self.area._panels
        names = [name for name in self.names if name in panels]
        if not names:
            return
        long, deep, font = (height if self.upright else width), (width if self.upright else height), self.font(0.95)
        icon, pad, gap, between = self.px(16), self.px(10), self.px(6), self.px(4)
        sides = {name: 2 * pad + (icon + gap if panels[name].icon else 0) for name in names}
        wide = [font.measure(panels[name].caption) + sides[name] for name in names]
        sizes, floor = cap_widths(wide, max(0, long - between * (len(names) - 1)), self.px(44)), self.px(44) + between
        first = max(0, names.index(self.current) - max(1, long // floor) + 1) if self.current in names and sum(sizes) > long else 0
        at = 0
        for name, size in list(zip(names, sizes))[first:]:
            if at >= long:
                break
            out = self.area._out == name
            fill = palette["accent_soft"] if out else look.blend(self, self.backdrop(), palette["text"], 0.09 if name == self._over else 0.04)
            ink = palette["accent" if out else "text" if name == self._over else "text_muted"]
            box = (1, at, deep - 1, at + size) if self.upright else (at, 1, at + size, deep - 1)
            if self.classic:  # a raised tab; the one whose panel is out lies in
                fill, ink = palette["surface_alt" if out else "window"], palette["text"]
            elif out and look.solid(self):
                fill, ink = look.chosen(self, palette)
            self.round_rect(*box, self.px(6), fill=fill, relief="sunken" if out else "raised")
            along, across = at + pad, deep / 2
            if panels[name].icon:
                place = (across - icon / 2, along) if self.upright else (along, across - icon / 2)
                self.stamp(icons.image(self, panels[name].icon, icon, ink), *place)
                along += icon + gap
            text = ctl.fit_text(font, panels[name].caption, at + size - pad - along + 1)
            if self.side == "left":  # the text is read from below
                self.create_text(across, along + font.measure(text), text=text, angle=90, anchor="w", font=font, fill=ink)
            elif self.side == "right":
                self.create_text(across, along, text=text, angle=270, anchor="w", font=font, fill=ink)
            else:
                self.create_text(along, across, text=text, anchor="w", font=font, fill=ink)
            if name == self.current:
                self.ring(*box, palette, self.px(6))
            self._spots.append((at, at + size, name))
            at += size + between


class _Sash(tk.Frame):
    """The room between two parts, with a line that lights up under the pointer. It reports how far it is dragged."""

    def __init__(self, area: DockArea, begin: Callable[[], None], moved: Callable[[int], None]) -> None:
        super().__init__(area, borderwidth=0, highlightthickness=0)
        self.flat, self.lit, self._held = True, False, 0
        self._moved = moved
        self.line = tk.Frame(self, borderwidth=0)
        for part in (self, self.line):
            part.bind("<ButtonPress-1>", lambda event: self._hold(event, begin))
            part.bind("<B1-Motion>", lambda event: moved((event.x_root if self.flat else event.y_root) - self._held))
            part.bind("<ButtonRelease-1>", lambda event: self._light(self._under(event)))
        self.bind("<Enter>", lambda _event: self._light(True))
        self.bind("<Leave>", lambda event: self._light(False) if not event.state & 0x100 and not self._under(event) else None)

    def _under(self, event: tk.Event) -> bool:
        """Whether the pointer is on the splitter; moving onto its line also leaves the frame. The X server is asked,
        because the splitter may have moved away from under the pointer."""
        return self.winfo_containing(event.x_root, event.y_root) in (self, self.line)

    def _hold(self, event: tk.Event, begin: Callable[[], None]) -> None:
        self._held = event.x_root if self.flat else event.y_root
        begin()

    def _light(self, lit: bool) -> None:
        self.lit = lit
        self.restyle()

    def turn(self, flat: bool) -> None:
        self.flat = flat
        self.configure(cursor="sb_h_double_arrow" if flat else "sb_v_double_arrow")
        self.restyle()

    def restyle(self) -> None:
        self.configure(background=str(self.master.cget("background")))  # type: ignore[union-attr]
        if not self.lit:
            self.line.place_forget()
            return
        self.line.configure(background=look.colours(self)["text_muted" if overlay.classic(self) else "accent"])  # plain grey on the old desktops
        thick, pad = look.px(self, 2), look.px(self, 8)
        if self.flat:
            self.line.place(relx=0.5, y=pad, width=thick, relheight=1, height=-2 * pad, anchor="n")
        else:
            self.line.place(rely=0.5, x=pad, height=thick, relwidth=1, width=-2 * pad, anchor="w")


class _Guide(ctl.Control):
    """A place where a dragged panel can be dropped: a small window with the part it will take."""

    default_size = (GUIDE, GUIDE)
    focusable = False

    def __init__(self, area: DockArea, side: str, beside: str) -> None:
        self.side, self.beside = side, beside
        self.lit = False
        self.areas: list[overlay.Area] = []
        super().__init__(area)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        overlay.paint_behind(self, self.areas)
        if self.classic:  # a small button that goes in when the panel would land there
            self.round_rect(0, 0, width, height, self.px(6), fill=palette["surface_alt" if self.lit else "window"], relief="pressed" if self.lit else "raised")
        else:
            self.round_rect(0, 0, width, height, self.px(6), fill=palette["accent_soft" if self.lit else "surface"],
                            outline=palette["accent" if self.lit else "border"], width=self.px(1))
        wide, high, line = self.px(20), self.px(18), self.px(1)
        left, top = (width - wide) // 2, (height - high) // 2
        ink, part = palette["accent" if self.lit else "text_muted"], self.px(9 if self.beside else 6)
        boxes = {"left": (0, 0, part, high), "right": (wide - part, 0, wide, high), "top": (0, 0, wide, part), "bottom": (0, high - part, wide, high),
                 "tabs": (0, self.px(5), wide, high)}
        self.create_rectangle(left, top, left + wide, top + high, fill=look.ground(self, palette), width=0)
        for x, y, right, bottom in ((0, 0, wide, line), (0, high - line, wide, high), (0, 0, line, high), (wide - line, 0, wide, high)):
            self.create_rectangle(left + x, top + y, left + right, top + bottom, fill=ink, width=0)
        x, y, right, bottom = boxes[self.side]
        self.create_rectangle(left + x, top + y, left + right, top + bottom, fill=palette["accent"], width=0)
        if self.side == "tabs":
            self.create_rectangle(left, top, left + self.px(9), top + self.px(6), fill=palette["accent"], width=0)


class _Preview(tk.Frame):
    """The box that shows where a dragged panel will land."""

    def __init__(self, area: DockArea, panel: DockPanel) -> None:
        super().__init__(area, borderwidth=0)
        self.backing = look.Backing(self, radius=8)
        self.label = tk.Label(self, text=ctl.fit_text(look.font(self, weight="bold"), panel.caption, look.px(self, 240)), compound="left", padx=0,
                              borderwidth=0, font=look.font(self, weight="bold"))
        self.icon = panel.icon
        self.label.place(x=look.px(self, 14), y=look.px(self, 10))  # like the title it will have, clear of the guides
        look.follow(self, self.restyle)
        self.restyle()

    def restyle(self) -> None:
        palette = look.colours(self)
        fill, ink = palette["accent_soft"], palette["accent"]
        if overlay.classic(self):  # a grey box with a dark line: the outline that was dragged on the old desktops
            fill, ink = palette["surface_alt"], palette["text"]
            self.backing.relief = ""
        self.configure(background=fill)
        self.backing.paint(fill, ink, look.px(self, 2))
        self.label.configure(background=fill, foreground=ink)
        if self.icon:
            self.label.configure(image=icons.image(self, self.icon, look.px(self, 16), ink), text=f"  {self.label.cget('text').strip()}")


class _Card(tk.Frame):
    """The rounded box of a docked group with its title. The panels lie on top of it."""

    def __init__(self, area: DockArea) -> None:
        super().__init__(area, borderwidth=0)
        self.backing = look.Backing(self, radius=8)
        self.header = _Header(self, area)
        inset = look.px(self, look.Backing.INSET)
        self.header.place(x=inset, y=inset, relwidth=1, width=-2 * inset, height=look.px(self, HEADER))
        tk.Misc.lower(self)

    def restyle(self) -> None:
        palette = look.colours(self)
        self.configure(background=str(self.master.cget("background")))  # type: ignore[union-attr]
        self.backing.paint(look.ground(self, palette), palette["border"], look.px(self, 1))


# -- panels -------------------------------------------------------------------------------------------------------------


class DockPanel(tk.Frame, tk.Wm):
    """One panel. Its contents go into ``body``. While it floats this very frame is the window."""

    def __init__(self, area: DockArea, key: str) -> None:
        super().__init__(area, borderwidth=0, highlightthickness=0)
        self.area, self.key = area, key
        self.icon, self.closable, self.side = "", True, "left"
        self._caption = key
        self.least = (0, 0)
        self.extents = [0, 0]  # the width at the left or right and the height at the top or bottom, in screen pixels
        self.mode, self.before = "hidden", "docked"
        self.edge = "left"  # where it folds away
        self.place_on_screen: Box | None = None  # of the floating window
        self.is_window = False
        self.folded = False  # to its title, by a drag: its height is not one to remember
        self.header: _Header | None = None
        self.body = tk.Frame(self, borderwidth=0)
        self.body.pack(fill="both", expand=True)
        self._ground = overlay.Ground(self, parts=(self.body,), chosen=True, repaint=self.restyle)
        self.restyle()  # now: the contents that are built next take their colours from the body

    @property
    def caption(self) -> str:
        """The text of the title and the tab."""
        return self._caption

    @caption.setter
    def caption(self, caption: str) -> None:
        self._caption = str(caption)
        if self.is_window:
            self.wm_title(self._caption)
        self.area._refresh()

    def restyle(self) -> None:
        palette = look.colours(self)
        tk.Misc.configure(self, background=look.ground(self, palette), highlightbackground=palette["border"], highlightcolor=palette["border"])
        self._ground.paint()

    def show_header(self, shown: bool) -> None:
        """A floating or slid out panel carries its own title."""
        if not shown:
            if self.header is not None:
                self.header.pack_forget()
            return
        if self.header is None:
            self.header = _Header(self, self.area)
        self.header.pack(side="top", fill="x", before=self.body, padx=look.px(self, 4))


@dataclass(eq=False)
class _Drag:
    """What the pointer is moving."""

    panel: DockPanel
    header: _Header
    start: tuple[int, int]
    grip: tuple[int, int]  # where in the panel it was taken
    twice: bool = False
    going: bool = False
    order: list[str] = field(default_factory=list)  # the tabs before
    front: str = ""
    window: Box | None = None
    guides: list[_Guide] = field(default_factory=list)
    over: str = ""  # the panel, or the central area, with guides on it
    target: _Guide | None = None
    preview: _Preview | None = None
    chip: tk.Toplevel | None = None
    keys: tuple[str, tuple[str, ...]] | None = None  # the widget with the keyboard and its binding tags


# -- the area -----------------------------------------------------------------------------------------------------------


class DockArea(tk.Frame):
    """A central area with panels around it. See the module text.

    ``on_close(key)`` may return False to keep a panel that the user closes. ``on_layout()`` is called, once the event
    loop is idle, after panels were moved, resized, shown or hidden."""

    on_close: Callable[[str], Any] | None = None
    on_layout: Callable[[], Any] | None = None

    def __init__(self, master: tk.Misc, central_minsize: tuple[int, int] = (200, 120), animated: bool = True, **options: Any) -> None:
        self._central_least = _pair(central_minsize, "central_minsize")
        options.setdefault("width", look.px(master, 800))
        options.setdefault("height", look.px(master, 500))
        super().__init__(master, **options)
        self.animated = bool(animated)
        self._ground = overlay.Ground(self, chosen="background" in options or "bg" in options, repaint=self._restyle)
        self.central = tk.Frame(self, borderwidth=0)
        self._ground.add(self.central)
        self._panels: dict[str, DockPanel] = {}
        self._tree = _Tree()
        self._plan = _Plan()
        self._cards: dict[_Group, _Card] = {}
        self._sashes: list[_Sash] = []
        self._held: _Cut | None = None
        self._strips = {side: _Strip(self, side) for side in EDGES}
        self._inner: Box = (0, 0, 0, 0)  # what the strips leave
        self._places: dict[tk.Misc, Box] = {}
        self._last: dict[str, str] = {}  # the widget that had the keyboard in each panel
        self._lit = ""
        self._drag: _Drag | None = None
        self._queued = self._told = self._looking = False
        self._out = ""  # the auto-hidden panel that is over the centre
        self._reach = 0.0  # how far it is out
        self._sliding: str | None = None
        self._out_sash = _Sash(self, self._hold_out, self._resize_out)
        self._out_held = 0
        self._top = self.winfo_toplevel()
        self._bindings = [(sequence, self._top.bind(sequence, handler, add="+")) for sequence, handler in (
            ("<F6>", lambda event: self._next_panel(event, 1)), ("<Shift-F6>", lambda event: self._next_panel(event, -1)),
            ("<FocusIn>", self._focus_came), ("<ButtonPress>", self._pressed_outside), ("<Escape>", self._escape))]
        self.bind("<Configure>", lambda event: self._arrange() if event.widget is self else None, add="+")
        self.bind("<Destroy>", self._gone, add="+")
        look.follow(self, self._restyle)
        self._restyle()

    # -- panels ----------------------------------------------------------------------------------------------------------

    def add(self, key: str, title: str, build_or_widget: Any = None, side: str = "left", icon: str = "", closable: bool = True,
            beside: str | None = None, size: int | None = None, minsize: tuple[int, int] = (120, 60)) -> DockPanel:
        """Add a panel. ``build_or_widget`` is a function or a widget class that is called with the panel's ``body``, a
        widget that was created in ``area.body(key)``, or None to fill ``panel.body`` later.

        At a ``side`` where panels are docked already it goes next to them; ``beside`` names another panel (or
        ``"central"``) whose side it takes, and with ``side="tabs"`` it shares that panel's place, behind it. ``size`` is
        the width at the left or right and the height at the top or bottom; sizes are in design pixels. The user cannot
        close a panel that is not ``closable``: when it floats, the close button of its window docks it."""
        if not isinstance(key, str) or not key or key == CENTRAL or (key in self._panels and self._panels[key].mode != "new"):
            raise ValueError(f"key must be a new, non-empty text other than {CENTRAL!r}, not {key!r}")
        self._check_target(key, side, beside)
        if icon and icon not in icons.names():
            raise ValueError(f"icon must be the name of an icon, not {icon!r}")
        least = _pair(minsize, "minsize")
        if size is not None:
            ctl.whole(size, "size", 20, 10000)
        prepared = key in self._panels
        if isinstance(build_or_widget, tk.Misc):
            if not prepared or not str(build_or_widget).startswith(f"{self._panels[key].body}"):
                raise ValueError(f"build_or_widget must be created in area.body({key!r}), or be a function that gets it: {build_or_widget} has another parent")
        elif build_or_widget is not None and not callable(build_or_widget):
            raise ValueError(f"build_or_widget must be a function, a widget class, a widget or None, not {build_or_widget!r}")
        self.body(key)
        panel = self._panels[key]
        panel._caption, panel.icon, panel.closable, panel.side = str(title), icon, bool(closable), side
        panel.least = least
        towards = self._tree.side_of(beside) if side == "tabs" and beside is not None else side
        panel.extents = [look.px(self, size if size is not None and towards in ("left", "right") else 260),
                         look.px(self, size if size is not None and towards in ("top", "bottom") else 200)]
        try:
            made = build_or_widget(panel.body) if callable(build_or_widget) else build_or_widget
        except Exception:
            self._panels.pop(key)
            panel.destroy()
            raise
        if isinstance(made, tk.Widget) and made is not panel.body and not made.winfo_manager():
            made.pack(fill="both", expand=True)
        front = self._tree.leaf(beside).active if side == "tabs" and beside is not None else key
        self._put_in_tree(panel, side, beside)
        self._tree.leaf(key).active = front  # a program that opens with several tabs starts on the first
        panel.mode = "docked"
        panel.restyle()
        self._arrange_later()
        return panel

    def body(self, key: str) -> tk.Frame:
        """The frame that holds the contents of a panel. For a key that is not added yet it is made, so that a widget
        can be created in it and passed to ``add``."""
        if key not in self._panels:
            if not isinstance(key, str) or not key or key == CENTRAL:
                raise ValueError(f"key must be a non-empty text other than {CENTRAL!r}, not {key!r}")
            panel = self._panels[key] = DockPanel(self, key)
            panel.mode = "new"
            panel.bind("<Destroy>", lambda event: self._forget(panel) if event.widget is panel else None, add="+")
            panel.bind("<FocusIn>", self._focus_came, add="+")
            panel.bind("<Configure>", lambda event: self._unfolded(panel, event) if event.widget is panel else None, add="+")
        return self._panels[key].body

    def panel(self, key: str) -> DockPanel:
        """The panel of a key; its ``caption`` can be changed at any time."""
        panel = self._panels.get(key) if isinstance(key, str) else None
        if panel is None or panel.mode == "new":
            raise ValueError(f"key must be the key of a panel, not {key!r}")
        return panel

    def panels(self) -> list[str]:
        """The keys of all panels, also of the hidden ones, in the order of the layout."""
        return self._tree.names()

    def remove(self, key: str) -> None:
        """Take a panel away for good and destroy its contents."""
        panel = self.panel(key)
        with self._keeping_focus():
            panel.destroy()

    def _forget(self, panel: DockPanel) -> None:
        """A panel was destroyed, by ``remove`` or by the program."""
        if self._panels.get(panel.key) is not panel:
            return
        if self._drag is not None and self._drag.panel is panel:
            self._end_drag()
        del self._panels[panel.key]
        self._last.pop(panel.key, None)
        self._places.pop(panel, None)
        self._tree.remove(panel.key)
        if self._out == panel.key:
            self._drop_out()
        if look.alive(self):
            self._arrange_later()

    # -- showing and hiding ---------------------------------------------------------------------------------------------

    def mode(self, key: str) -> str:
        """``docked``, ``floating``, ``auto`` (folded into the tabs at a side) or ``hidden``."""
        return self.panel(key).mode

    def is_visible(self, key: str) -> bool:
        """Whether a panel is open: docked (also behind another tab), floating or auto-hidden."""
        return self.panel(key).mode != "hidden"

    def show(self, key: str) -> None:
        """Open a hidden panel where it was, in front of the tabs it shares a place with. The keyboard stays where it is."""
        panel = self.panel(key)
        with self._keeping_focus():
            if panel.mode == "hidden":
                panel.mode = panel.before
            self._tree.leaf(key).active = key
            self._arrange()
        self._tell()

    def hide(self, key: str) -> None:
        """Close a panel without asking ``on_close``. It keeps its contents and its place."""
        panel = self.panel(key)
        if panel.mode != "hidden":
            panel.before = panel.mode
            self._change_mode(panel, "hidden")

    def close(self, key: str) -> bool:
        """What the close button does: hide the panel unless ``on_close`` returns False. Returns whether it was closed."""
        self.panel(key)
        if self.on_close is not None and self.on_close(key) is False:
            return False
        if key in self._panels:  # the handler may have removed it
            self.hide(key)
        return True

    def activate(self, key: str) -> None:
        """Show a panel, in front of its tabs, and give it the keyboard."""
        panel = self.panel(key)
        self.show(key)
        if panel.mode == "auto":
            self._slide_out(key)
        elif panel.mode == "floating":
            panel.wm_deiconify()
            panel.lift()
        self._focus_into(key, panel.body, panel.is_window)

    def _let_go(self, panel: DockPanel) -> None:
        """The program moves a panel. A drag of it ends, because its title may go and with it the release of the button."""
        if self._drag is not None and self._drag.panel is panel:
            self._end_drag()

    def _change_mode(self, panel: DockPanel, mode: str) -> None:
        self._let_go(panel)
        with self._keeping_focus():
            self._note_extents(panel)
            panel.mode = mode
            self._arrange()
        self._tell()

    # -- moving ---------------------------------------------------------------------------------------------------------

    def _check_target(self, key: str, side: str, beside: str | None) -> None:
        if side not in SIDES:
            raise ValueError(f"side must be one of {', '.join(SIDES)}, not {side!r}")
        known = beside is None or beside == CENTRAL or (isinstance(beside, str) and beside in self._tree.names())
        if not known or beside == key:
            raise ValueError(f"beside must be the key of another panel or {CENTRAL!r}, not {beside!r}")
        if side == "tabs" and beside in (None, CENTRAL):
            raise ValueError(f"beside must be the key of a panel for side 'tabs', not {beside!r}")

    def _put_in_tree(self, panel: DockPanel, side: str, beside: str | None) -> None:
        pixels = panel.extents[0 if side in ("left", "right") else 1]
        if beside is not None:
            self._tree.dock_beside(panel.key, side, beside, pixels)
        else:
            self._tree.dock_default(panel.key, side, pixels)

    def dock(self, key: str, side: str | None = None, beside: str | None = None) -> None:
        """Dock a panel: along a whole ``side`` of the area, at that side of the panel ``beside`` (or of ``"central"``),
        or with ``side="tabs"`` in the place of that panel. Without a side it returns to its last place."""
        panel = self.panel(key)
        if side is None:
            if beside is not None:
                raise ValueError(f"side must be given together with beside {beside!r}")
        else:
            self._check_target(key, side, beside)
        self._let_go(panel)
        with self._keeping_focus():
            self._note_extents(panel)
            if side is not None:
                self._move_in(self._tree, panel, side, beside)
            panel.mode = "docked"
            self._tree.leaf(key).active = key
            self._arrange()
        self._tell()

    @staticmethod
    def _move_in(tree: _Tree, panel: DockPanel, side: str, beside: str | None) -> None:
        pixels = panel.extents[0 if side in ("left", "right") else 1]
        if beside is None:
            tree.dock_edge(panel.key, side, pixels)
        else:
            tree.dock_beside(panel.key, side, beside, pixels)

    def float(self, key: str, x: int | None = None, y: int | None = None) -> None:
        """Make a panel a window of its own, at a place on the screen or where it was before."""
        panel = self.panel(key)
        for name, value in (("x", x), ("y", y)):
            if value is not None:
                ctl.whole(value, name, -100000, 100000)
        self._note_window(panel)
        if x is not None or y is not None or panel.place_on_screen is None:
            left, top, width, height = panel.place_on_screen or self._first_window(panel)
            panel.place_on_screen = clamp_window(left if x is None else x, top if y is None else y, width, height, self._screen())
            if panel.is_window:
                self._set_window(panel)
        self._change_mode(panel, "floating")

    def auto_hide(self, key: str, side: str | None = None) -> None:
        """Fold a panel into the tabs at a side: the one it is docked at, or ``side``."""
        panel = self.panel(key)
        if side is not None and side not in EDGES:
            raise ValueError(f"side must be one of {', '.join(EDGES)}, not {side!r}")
        panel.edge = side or self._tree.side_of(key)
        self._change_mode(panel, "auto")

    def _toggle_pin(self, key: str) -> None:
        self.dock(key) if self.mode(key) == "auto" else self.auto_hide(key)

    def _bring_front(self, key: str) -> None:
        """Change the tab with the keyboard on the title: it stays there."""
        with self._keeping_focus():
            self._tree.leaf(key).active = key
            self._arrange()
        self._tell()

    def _shift_tab(self, key: str, step: int) -> None:
        """Move a tab by one place among those on show."""
        names, shown = self._tree.leaf(key).names, self._tree.leaf(key).shown(self._docked())
        if key in shown and 0 <= shown.index(key) + step < len(shown):
            other = shown[shown.index(key) + step]
            names.remove(key)
            names.insert(names.index(other) + (step > 0), key)
            self._refresh()
            self._tell()

    def resize(self, key: str, width: int = 0, height: int = 0) -> None:
        """Make a panel wider or higher by so many pixels, as far as the minimum sizes allow."""
        panel = self.panel(key)
        ctl.whole(width, "width")
        ctl.whole(height, "height")
        if panel.mode == "floating":
            self._note_window(panel)
            if panel.place_on_screen is not None:
                left, top, wide, high = panel.place_on_screen
                panel.place_on_screen = left, top, max(look.px(self, 80), wide + width), max(look.px(self, 60), high + height)
                self._set_window(panel)
        elif self._out == key:
            axis = 0 if panel.edge in ("left", "right") else 1
            self._hold_out()
            self._resize_out((width, height)[axis] * (1 if panel.edge in ("left", "top") else -1))
        elif panel.mode == "docked":
            for flat, change in ((True, width), (False, height)):
                if change:
                    self._resize_docked(key, flat, change)
            self._arrange()
        self._tell()

    def _resize_docked(self, key: str, flat: bool, change: int) -> None:
        for split, index in reversed(self._tree.way_to(key)):
            for cut in self._plan.cuts:
                if cut.split is split and split.flat == flat and index in (cut.before, cut.after):
                    self._tree.move_cut(cut, change if index == cut.before else -change)
                    return

    # -- the menu -------------------------------------------------------------------------------------------------------

    def _menu_of(self, key: str) -> list[Any]:
        """Everything that dragging and the buttons can do."""
        panel, items = self.panel(key), []
        others = [name for group in self._tree.groups() for name in group.shown(self._docked()) if name != key]
        items.append(MenuItem("Dock", lambda: self.dock(key)) if panel.mode in ("floating", "auto") else MenuItem("Float", lambda: self.float(key)))
        if panel.mode == "auto":
            items.append(MenuItem("Float", lambda: self.float(key)))
        items.append("-")
        items += [MenuItem(f"Dock {side}", lambda side=side: self.dock(key, side)) for side in EDGES]
        beside: list[Any] = [MenuItem(f"{word} the central area", lambda side=side: self.dock(key, side, CENTRAL)) for side, word in _WORDS.items()]
        neighbours = [next((name for name in [group.front(self._docked()), *group.shown(self._docked())] if name and name != key), "")
                      for group in self._tree.groups()]
        for other in filter(None, neighbours):  # one of the tabs stands for all of them
            beside.append("-")
            beside += [MenuItem(f"{word} {self._panels[other].caption[:40]}", lambda side=side, other=other: self.dock(key, side, other))
                       for side, word in _WORDS.items()]
        items.append(MenuItem("Dock beside", items=beside))
        together = [MenuItem(self._panels[other].caption[:40] or other, lambda other=other: self.dock(key, "tabs", other)) for other in others]
        items.append(MenuItem("Dock as a tab of", items=together, enabled=bool(together)))
        items += ["-", MenuItem("Auto-hide", lambda: self._toggle_pin(key), checked=panel.mode == "auto")]
        if panel.closable:
            items.append(MenuItem("Close", lambda: self.close(key), icon="close"))
        return items

    # -- making the widgets match the layout ------------------------------------------------------------------------------

    def _docked(self) -> set[str]:
        return {key for key, panel in self._panels.items() if panel.mode == "docked"}

    def _least(self, leaf: Any) -> tuple[int, int]:
        if isinstance(leaf, _Centre):
            return look.px(self, self._central_least[0]), look.px(self, self._central_least[1])
        shown = [self._panels[name].least for name in leaf.shown(self._docked())]
        edge = 2 * look.px(self, look.Backing.INSET)
        return look.px(self, max(size[0] for size in shown)) + edge, look.px(self, max(size[1] for size in shown) + HEADER) + edge

    def _arrange_later(self) -> None:
        if not self._queued:
            self._queued = True
            look.later(self, lambda: self._arrange() if self._queued else None)

    def _put(self, widget: tk.Misc, box: Box | None) -> None:
        """Place a widget, or take it away, when that changes anything."""
        if box is not None and (box[2] < 1 or box[3] < 1):
            box = None
        if self._places.get(widget) != box:
            if box is None:
                del self._places[widget]
                if look.alive(widget):  # the area may be closing
                    widget.place_forget()  # type: ignore[attr-defined]
            else:
                self._places[widget] = box
                widget.place(x=box[0], y=box[1], width=box[2], height=box[3])  # type: ignore[attr-defined]

    def _arrange(self) -> None:
        self._queued = False
        if self._out and self._panels[self._out].mode != "auto":
            self._drop_out()
        for panel in self._panels.values():
            if panel.is_window and panel.mode != "floating":
                self._leave_window(panel)
        width, height = self.winfo_width(), self.winfo_height()
        if width > 1 and height > 1:
            self._place_strips(width, height)
            self._plan = self._tree.plan(self._inner, self._docked(), self._least, look.px(self, GAP))
            self._put(self.central, self._plan.central)
            self._place_groups()
            self._place_sashes()
            if self._out:
                self._put_out()
        for panel in self._panels.values():
            if panel.mode == "floating" and not panel.is_window:
                self._enter_window(panel)
        self._refresh()

    def _place_strips(self, width: int, height: int) -> None:
        thick, gap = look.px(self, STRIP), look.px(self, 4)
        names = {side: [name for name in self._tree.names() if self._panels[name].mode == "auto" and self._panels[name].edge == side] for side in EDGES}
        room = {side: thick + gap if names[side] else 0 for side in EDGES}
        left, top = room["left"], room["top"]
        self._inner = (left, top, max(0, width - left - room["right"]), max(0, height - top - room["bottom"]))
        boxes = {"left": (0, top, thick, self._inner[3]), "right": (width - thick, top, thick, self._inner[3]),
                 "top": (left, 0, self._inner[2], thick), "bottom": (left, height - thick, self._inner[2], thick)}
        for side, strip in self._strips.items():
            strip.show(names[side])
            self._put(strip, boxes[side] if names[side] else None)

    def _place_groups(self) -> None:
        docked, inset, head = self._docked(), look.px(self, look.Backing.INSET), look.px(self, HEADER)
        groups = self._tree.groups()
        for group in [group for group in self._cards if group not in groups]:
            card = self._cards.pop(group)
            self._places.pop(card, None)
            card.destroy()
        for group in groups:
            box = self._plan.groups.get(group)
            if box is not None and group not in self._cards:
                self._cards[group] = _Card(self)
                self._cards[group].restyle()
            if group in self._cards:
                self._put(self._cards[group], box)
            front = group.front(docked)
            for name in group.names:
                panel = self._panels[name]
                if name == front and box is not None:
                    panel.show_header(False)
                    self._put(panel, (box[0] + inset, box[1] + inset + head, box[2] - 2 * inset, box[3] - 2 * inset - head))
                elif name != self._out and not panel.is_window:
                    self._put(panel, None)

    def _place_sashes(self) -> None:
        cuts = self._plan.cuts
        while len(self._sashes) < len(cuts):
            at = len(self._sashes)
            self._sashes.append(_Sash(self, lambda at=at: self._hold(at), self._drag_sash))
        for index, sash in enumerate(self._sashes):
            if index < len(cuts):
                if sash.flat != cuts[index].split.flat or sash not in self._places:
                    sash.turn(cuts[index].split.flat)
                self._put(sash, cuts[index].box)
            else:
                self._put(sash, None)

    def _hold(self, index: int) -> None:
        self._held = self._plan.cuts[index] if index < len(self._plan.cuts) else None

    def _drag_sash(self, distance: int) -> None:
        if self._held is not None:
            self._tree.move_cut(self._held, distance)
            self._arrange_later()
            self._tell()

    def _refresh(self) -> None:
        """Bring the titles up to date."""
        docked = self._docked()
        for group, card in self._cards.items():
            front = group.front(docked)
            if front:
                card.header.show(group.shown(docked), front, self._lit == front)
        for key, panel in self._panels.items():
            if panel.header is not None and (panel.is_window or self._out == key):
                panel.header.show([key], key, self._lit == key)
        for strip in self._strips.values():
            if strip.names:
                strip.invalidate()

    def _restyle(self) -> None:
        self._ground.paint()
        for part in (*self._cards.values(), *(panel for panel in self._panels.values()), *self._sashes, self._out_sash):
            part.restyle()

    def _tell(self) -> None:
        """Report a changed layout, once for any number of changes in a row."""
        if self.on_layout is not None and not self._told:
            self._told = True
            look.later(self, self._report)

    def _report(self) -> None:
        self._told = False
        if self.on_layout is not None:
            self.on_layout()

    def _note_extents(self, panel: DockPanel) -> None:
        """Remember how large a docked panel is, for the next place it goes to."""
        if panel.mode != "docked":
            return
        way, box = self._tree.way_to(panel.key), self._plan.groups.get(self._tree.leaf(panel.key))
        if box is None:
            return
        panel.extents[0 if way[-1][0].flat else 1] = box[2 if way[-1][0].flat else 3]
        flat = self._tree.side_of(panel.key) in ("left", "right")
        panel.extents[0 if flat else 1] = box[2 if flat else 3]

    # -- floating windows -----------------------------------------------------------------------------------------------

    def _screen(self) -> Box:
        return (self.winfo_vrootx(), self.winfo_vrooty(), max(self.winfo_vrootwidth(), self.winfo_screenwidth()),
                max(self.winfo_vrootheight(), self.winfo_screenheight()))

    def _first_window(self, panel: DockPanel) -> Box:
        """Where a panel floats the first time: near its docked place and as large, within reason."""
        shift = look.px(self, 32)
        if panel.winfo_ismapped() and panel.winfo_width() > 1:
            width, height = min(panel.winfo_width(), look.px(self, 520)), min(panel.winfo_height() + look.px(self, HEADER), look.px(self, 420))
            return panel.winfo_rootx() + shift, panel.winfo_rooty() + shift, width, height
        return self.winfo_rootx() + shift, self.winfo_rooty() + shift, max(panel.extents[0], look.px(self, 200)), max(panel.extents[1], look.px(self, 160))

    def _set_window(self, panel: DockPanel) -> None:
        if panel.place_on_screen is not None:
            left, top, width, height = panel.place_on_screen
            panel.wm_geometry(f"{width}x{height}+{left}+{top}")  # "+-5" is left of the screen, "-5" would count from the right

    def _set_minsize(self, panel: DockPanel) -> None:
        panel.wm_minsize(look.px(self, max(80, panel.least[0])), look.px(self, panel.least[1] + HEADER))

    def _unfolded(self, panel: DockPanel, event: tk.Event) -> None:
        """The window manager gave the window its height back after a drag, which takes it a moment."""
        if panel.folded and self._drag is None and event.height > look.px(self, HEADER):
            panel.folded = False

    def _note_window(self, panel: DockPanel) -> None:
        if panel.is_window and not panel.folded:
            box = _window_box(panel)
            if box is not None:
                panel.place_on_screen = box

    def _enter_window(self, panel: DockPanel) -> None:
        if panel.place_on_screen is None:
            panel.place_on_screen = self._first_window(panel)
        self._put(panel, None)
        panel.configure(highlightthickness=0)
        panel.show_header(True)
        self.tk.call("wm", "manage", panel)
        panel.is_window = True
        panel.wm_withdraw()  # its geometry counts only for a window that is not on the screen yet
        panel.wm_title(panel.caption)
        panel.wm_transient(self.winfo_toplevel())  # type: ignore[call-overload]
        # The window manager has a close button for every window: a panel that cannot be closed goes back to its place.
        panel.wm_protocol("WM_DELETE_WINDOW", lambda: self.close(panel.key) if panel.closable else self.dock(panel.key))
        self._set_minsize(panel)
        self._set_window(panel)
        self._retag(panel, True)
        panel.wm_deiconify()

    def _leave_window(self, panel: DockPanel) -> None:
        self._note_window(panel)
        if self._focus_path().startswith(str(panel)):
            self._top.focus_force()  # the keyboard would go with the window
        self.tk.call("wm", "forget", panel)
        panel.is_window = panel.folded = False
        panel.show_header(False)
        self._retag(panel, False)

    def _retag(self, panel: DockPanel, floating: bool) -> None:
        """Correct the window among the binding tags of everything in the panel (see the module text)."""
        call, split = self.tk.call, self.tk.splitlist
        window, main, waiting = str(panel), str(self._top), [str(name) for name in split(call("winfo", "children", panel))]
        while waiting:
            name = waiting.pop()
            if str(call("winfo", "toplevel", name)) == name:
                continue  # a window of its own
            tags = [str(tag) for tag in split(call("bindtags", name))]
            if floating and (window in tags) != (main in tags):
                at = tags.index(main if main in tags else window)
                tags[at:at + 1] = [window, main]
                call("bindtags", name, tuple(tags))
            elif not floating and window in tags:
                tags = [tag if tag != window else main for tag in tags if tag != main or window not in tags]
                call("bindtags", name, tuple(tags))
            waiting += [str(child) for child in split(call("winfo", "children", name))]

    # -- the keyboard ---------------------------------------------------------------------------------------------------

    def _focus_path(self) -> str:
        """The widget with the keyboard; empty when another program has it."""
        return str(self.tk.call("focus", "-displayof", self))

    def _where(self, path: str) -> tuple[str, str]:
        """What part of the area a widget is in: ``body``, ``header``, ``strip`` or nothing, and of which panel."""
        for key, panel in self._panels.items():
            if _inside(path, panel):
                return ("header" if panel.header is not None and _inside(path, panel.header) else "body"), key
        for card in self._cards.values():
            if _inside(path, card):
                return "header", card.header.front
        for side, strip in self._strips.items():
            if _inside(path, strip):
                return "strip", side
        return ("body", CENTRAL) if _inside(path, self.central) else ("", "")

    def _on_show(self, key: str) -> bool:
        panel = self._panels.get(key)
        if panel is None:
            return False
        return panel.mode == "floating" or self._out == key or panel.mode == "docked" and self._tree.leaf(key).front(self._docked()) == key

    def _header_of(self, key: str) -> _Header | None:
        panel = self._panels[key]
        if panel.is_window or self._out == key:
            return panel.header
        card = self._cards.get(self._tree.leaf(key))
        return card.header if card is not None else None

    @contextlib.contextmanager
    def _keeping_focus(self) -> Iterator[None]:
        """The keyboard stays in the widget that has it while panels move, or goes to the centre when that widget hides."""
        path = self._focus_path()
        where, key = self._where(path) if path else ("", "")
        windows = {name for name, panel in self._panels.items() if panel.is_window}
        yield
        if not path:
            return
        target: Any = path
        if where == "strip":
            target = path if self._strips[key] in self._places else None
        elif where and key != CENTRAL:
            if where == "header" and not self._on_show(key):  # the tab that took its place
                key = next((card.header.front for card in self._cards.values() if card.winfo_exists() and _inside(path, card) and card in self._places), key)
            target = (path if where == "body" else self._header_of(key)) if self._on_show(key) else None
        if target is None or not self.tk.getboolean(self.tk.call("winfo", "exists", target)):
            self._focus_into(CENTRAL, self.central, True)
        elif windows != {name for name, panel in self._panels.items() if panel.is_window}:
            self.tk.call("focus", "-force", target)  # the window manager gives it to a new window
        elif str(target) != self._focus_path():
            self.tk.call("focus", target)

    def _focus_into(self, key: str, frame: tk.Misc, force: bool) -> None:
        """Give the keyboard to the widget of a part that had it last, or to the first one that takes it."""
        target = self._last.get(key, "")
        if not target or not self.tk.getboolean(self.tk.call("winfo", "exists", target)):
            self.update_idletasks()  # what is not on the screen yet is no candidate
            if not look.alive(frame):
                return
            target = str(self.tk.call("tk_focusNext", frame))
            if not _inside(target, frame):
                target = str((self._header_of(key) if key != CENTRAL else None) or frame.winfo_toplevel())
        self.tk.call("focus", *(["-force"] if force else []), target)

    def _focus_came(self, event: tk.Event) -> None:
        if not self._looking:
            self._looking = True
            look.later(self, self._look_at_focus)

    def _look_at_focus(self) -> None:
        """Remember where the keyboard is, light that title, and fold the open auto-hidden panel when it was left."""
        self._looking = False
        path = self._focus_path()
        where, key = self._where(path)
        if where == "body":
            self._last[key] = path
        if not path or self._drag is not None:
            return
        lit = key if where in ("body", "header") else ""
        if lit != self._lit:
            self._lit = lit
            self._refresh()
        if self._out and key != self._out and where != "strip" and str(self.tk.call("winfo", "toplevel", path)) == str(self.winfo_toplevel()):
            self._slide_in()

    def _next_panel(self, event: tk.Event, step: int) -> str | None:
        """F6: the central area, the docked panels in order, then the floating ones."""
        widget = event.widget if isinstance(event.widget, tk.Misc) else None
        while widget is not None and not isinstance(widget, DockArea):
            widget = widget.master
        if widget is not None and widget is not self or not self._panels or self._drag is not None:
            return None  # another area in the same window
        docked = self._docked()
        ring = [group.front(docked) for group in self._tree.groups() if group.front(docked)]
        ring += [key for key in self._tree.names() if self._panels[key].mode == "floating"]
        ring.insert(0, CENTRAL)
        where, key = self._where(self._focus_path())
        at = ring.index(key) if key in ring else (0 if step < 0 else -1)
        key = ring[(at + step) % len(ring)]
        if key == CENTRAL:
            self._focus_into(CENTRAL, self.central, True)
        else:
            self.activate(key)
            self._panels[key].body.focus_displayof()
        return "break"

    def _escape(self, _event: tk.Event) -> None:
        """Escape in an open auto-hidden panel folds it."""
        if self._out and self._drag is None:
            where, key = self._where(self._focus_path())
            if key == self._out or where == "strip":
                self._slide_in()

    # -- auto-hidden panels ---------------------------------------------------------------------------------------------

    def _slide_out(self, key: str) -> None:
        if self._out == key:
            return
        if self._out:
            self._drop_out()
        panel = self._panels[key]
        self._out, self._reach = key, 0.0 if self.animated else 1.0
        self._strips[panel.edge].current = key
        panel.show_header(True)
        panel.configure(highlightthickness=look.px(self, 1))
        self._put_out()
        panel.lift()
        self._out_sash.turn(panel.edge in ("left", "right"))
        self._out_sash.lift()
        for strip in self._strips.values():
            tk.Misc.lift(strip)
        self._refresh()
        if self.animated:
            self._slide()

    def _slide(self) -> None:
        self._sliding = None
        if self._out:
            self._reach = 1.0 if self._reach > 0.97 else self._reach + (1 - self._reach) * 0.4
            self._put_out()
            if self._reach < 1:
                self._sliding = look.later(self, self._slide, SLIDE_MS)

    def _out_size(self, panel: DockPanel) -> int:
        """How far the panel reaches over the centre; a part of the centre always stays in sight."""
        flat = panel.edge in ("left", "right")
        room, axis = self._inner[2 if flat else 3], 0 if flat else 1
        least = look.px(self, panel.least[axis] + (0 if flat else HEADER))
        return max(1, min(max(panel.extents[axis], least), room - look.px(self, 40)))

    def _put_out(self) -> None:
        panel = self._panels[self._out]
        left, top, width, height = self._inner
        size, bar = self._out_size(panel), look.px(self, 6)
        away = round(size * (1 - self._reach))
        boxes = {"left": ((left - away, top, size, height), (left - away + size, top, bar, height)),
                 "right": ((left + width - size + away, top, size, height), (left + width - size + away - bar, top, bar, height)),
                 "top": ((left, top - away, width, size), (left, top - away + size, width, bar)),
                 "bottom": ((left, top + height - size + away, width, size), (left, top + height - size + away - bar, width, bar))}[panel.edge]
        self._put(panel, boxes[0])
        self._put(self._out_sash, boxes[1])

    def _slide_in(self) -> None:
        """Fold the open panel. The keyboard goes to the centre when it was inside."""
        with self._keeping_focus():
            self._drop_out()
            self._refresh()

    def _drop_out(self) -> None:
        """Take the open auto-hidden panel off the screen."""
        if self._sliding is not None:
            look.cancel_later(self, self._sliding)
            self._sliding = None
        panel, self._out = self._panels.get(self._out), ""
        self._put(self._out_sash, None)
        if panel is not None:
            self._put(panel, None)
            panel.show_header(False)
            panel.configure(highlightthickness=0)

    def _hold_out(self) -> None:
        if self._out:
            self._out_held = self._out_size(self._panels[self._out])

    def _resize_out(self, distance: int) -> None:
        if self._out:
            panel = self._panels[self._out]
            flat = panel.edge in ("left", "right")
            size = self._out_held + (distance if panel.edge in ("left", "top") else -distance)
            panel.extents[0 if flat else 1] = max(look.px(self, panel.least[0] if flat else panel.least[1] + HEADER),
                                                  min(size, self._inner[2 if flat else 3] - look.px(self, 40)))
            self._put_out()
            self._tell()

    def _pressed_outside(self, event: tk.Event) -> None:
        if not self._out or self._drag is not None:
            return
        path = str(event.widget)
        if self._where(path)[1] != self._out and self._where(path)[0] != "strip" and not _inside(path, self._out_sash):
            self._slide_in()

    # -- dragging -------------------------------------------------------------------------------------------------------

    def _press(self, header: _Header, name: str, event: tk.Event, twice: bool = False) -> None:
        if name == "*":
            header.open_menu("*", event.x_root, event.y_root)
            return
        self._end_drag()
        key = name or header.front
        if key in self._panels:
            panel = self._panels[key]
            self._drag = _Drag(panel, header, (event.x_root, event.y_root),
                               (event.x_root - header.winfo_rootx(), event.y_root - header.winfo_rooty()), twice)

    def _motion(self, event: tk.Event) -> None:
        drag, x, y = self._drag, event.x_root, event.y_root
        if drag is None:
            return
        if not drag.going:
            if max(abs(x - drag.start[0]), abs(y - drag.start[1])) < DRAG_DISTANCE:
                return
            self._begin_drag(drag)
        if self._sorts_tabs(drag, x, y):
            self._clear_guides(drag)
            self._sort_tabs(drag, x)
            return
        self._follow(drag, x, y)
        self._show_guides(drag, x - self.winfo_rootx(), y - self.winfo_rooty())

    def _begin_drag(self, drag: _Drag) -> None:
        drag.going = True
        self._note_extents(drag.panel)  # the preview shows the size it will get
        if drag.panel.mode == "docked":
            group = self._tree.leaf(drag.panel.key)
            drag.order, drag.front = list(group.names), group.active
        elif drag.panel.is_window:
            self._note_window(drag.panel)
            drag.window = drag.panel.place_on_screen
            drag.panel.wm_minsize(1, 1)
        path = self._focus_path()
        if not path:
            drag.header.focus_force()
            path = str(drag.header)
        tags = tuple(str(tag) for tag in self.tk.splitlist(self.tk.call("bindtags", path)))
        drag.keys = path, tags
        # The keys go to this tag first: the keyboard stays where it is and Escape still reaches the drag.
        self.bind_class(f"TkRadDock{id(self)}", "<Escape>", lambda _event: (self._cancel_drag(), "break")[1])
        self.tk.call("bindtags", path, (f"TkRadDock{id(self)}", *tags))

    def _sorts_tabs(self, drag: _Drag, x: int, y: int) -> bool:
        """Whether the pointer is still on the row of tabs it took the panel from."""
        header, slack = drag.header, look.px(self, 10)
        if drag.panel.mode != "docked" or len(header.names) < 2:
            return False
        left, top = header.winfo_rootx(), header.winfo_rooty()
        return left - slack <= x < left + header.winfo_width() + slack and top - slack <= y < top + header.winfo_height() + slack

    def _sort_tabs(self, drag: _Drag, x: int) -> None:
        key, at = drag.panel.key, x - drag.header.winfo_rootx()
        spots = {name: (left + right) / 2 for left, right, name in drag.header._spots}
        shown = self._tree.leaf(key).shown(self._docked())
        here = shown.index(key)
        for index, other in enumerate(shown):
            if other in spots and other != key and (index > here and at > spots[other] or index < here and at < spots[other]):
                for _ in range(abs(index - here)):
                    self._shift_tab(key, 1 if index > here else -1)
                drag.header.redraw()  # the next move is measured against the new places
                return

    def _follow(self, drag: _Drag, x: int, y: int) -> None:
        """Move the floating window, or a small label for a panel that is still docked, with the pointer. Over the area
        the window folds to its title beside the pointer, or it would lie on the guides."""
        if drag.window is not None:
            left, top, width, height = drag.window
            left, top = left + x - drag.start[0], top + y - drag.start[1]
            drag.panel.place_on_screen = left, top, width, height
            if 0 <= x - self.winfo_rootx() < self.winfo_width() and 0 <= y - self.winfo_rooty() < self.winfo_height():
                drag.panel.folded = True
                height, left, top = look.px(self, HEADER), x + look.px(self, 14), y + look.px(self, 16)
            drag.panel.wm_geometry(f"{width}x{height}+{left}+{top}")
            return
        place = f"+{x + look.px(self, 14)}+{y + look.px(self, 16)}"
        if drag.chip is None:
            drag.chip = tooltip.bubble(self, ctl.fit_text(look.font(self), drag.panel.caption, look.px(self, 240)) or drag.panel.key)
            drag.chip.wm_geometry(place)
            drag.chip.wm_deiconify()
        drag.chip.wm_geometry(place)

    def _leaf_at(self, x: int, y: int) -> str:
        """The front panel, or the central area, at a place in the area."""
        docked = self._docked()
        for group, box in self._plan.groups.items():
            if box[0] <= x < box[0] + box[2] and box[1] <= y < box[1] + box[3]:
                return group.front(docked)
        left, top, width, height = self._plan.central
        return CENTRAL if left <= x < left + width and top <= y < top + height else ""

    def _show_guides(self, drag: _Drag, x: int, y: int) -> None:
        inside = 0 <= x < self.winfo_width() and 0 <= y < self.winfo_height()
        hit = next((guide for guide in reversed(drag.guides) if guide in self._places and _holds(self._places[guide], x, y)), None)
        if hit is None:
            over = self._leaf_at(x, y) if inside else ""
            if not inside:
                self._clear_guides(drag)
            elif not drag.guides or over and over != drag.over:
                self._make_guides(drag, over)
                hit = next((guide for guide in reversed(drag.guides) if _holds(self._places[guide], x, y)), None)
        if hit is not drag.target:
            if drag.target is not None and look.alive(drag.target):
                drag.target.lit = False
                drag.target.invalidate()
            drag.target = hit
            if hit is not None:
                hit.lit = True
                hit.invalidate()
            self._show_preview(drag)

    def _make_guides(self, drag: _Drag, over: str) -> None:
        """Four guides at the sides of the area and a cross of them on what is under the pointer."""
        self._clear_guides(drag)
        drag.over = over
        size, gap = look.px(self, GUIDE), look.px(self, 4)
        left, top, width, height = self._inner
        away, step = look.px(self, 10), size + gap
        middle_x, middle_y = left + (width - size) // 2, top + (height - size) // 2
        wanted = [("left", "", left + away, middle_y), ("right", "", left + width - size - away, middle_y),
                  ("top", "", middle_x, top + away), ("bottom", "", middle_x, top + height - size - away)]
        key = drag.panel.key
        group = self._tree.leaf(over) if over and over != CENTRAL else None
        alone = group is not None and group.shown(self._docked()) == [key]
        if over and not alone:
            box = self._plan.central if group is None else self._plan.groups[group]
            keep = size + away + gap + step  # clear of the guides at the sides when the area is large enough
            x = box[0] + (box[2] - size) // 2
            y = box[1] + (box[3] - size) // 2
            x = max(left + keep, min(x, left + width - keep - size)) if width >= 2 * keep + size else middle_x
            y = max(top + keep, min(y, top + height - keep - size)) if height >= 2 * keep + size else middle_y
            beside = CENTRAL if group is None else next(name for name in group.shown(self._docked()) if name != key)
            wanted += [("left", beside, x - step, y), ("right", beside, x + step, y), ("top", beside, x, y - step), ("bottom", beside, x, y + step)]
            if group is not None and key not in group.names:
                wanted.append(("tabs", beside, x, y))
        root_x, root_y, window = self.winfo_rootx(), self.winfo_rooty(), self.winfo_toplevel()
        for side, beside, x, y in wanted:
            guide = _Guide(self, side, beside)
            guide.areas = overlay.behind(window, root_x + x, root_y + y, size, size, skip=drag.guides)
            drag.guides.append(guide)
            self._put(guide, (x, y, size, size))

    def _show_preview(self, drag: _Drag) -> None:
        if drag.target is None:
            if drag.preview is not None:
                self._put(drag.preview, None)
            return
        if drag.preview is None:
            drag.preview = _Preview(self, drag.panel)
        self._put(drag.preview, self._landing(drag.panel, drag.target.side, drag.target.beside or None))
        drag.preview.lift()
        for guide in drag.guides:
            tk.Misc.lift(guide)

    def _landing(self, panel: DockPanel, side: str, beside: str | None) -> Box | None:
        """The box that the panel would get: the layout is worked out on a copy."""
        tree = copy.deepcopy(self._tree)
        self._move_in(tree, panel, side, beside)
        plan = tree.plan(self._inner, self._docked() | {panel.key}, lambda leaf: self._least_with(leaf, panel), look.px(self, GAP))
        return plan.groups.get(tree.leaf(panel.key))

    def _least_with(self, leaf: Any, panel: DockPanel) -> tuple[int, int]:
        mode, panel.mode = panel.mode, "docked"
        try:
            return self._least(leaf)
        finally:
            panel.mode = mode

    def _release(self, event: tk.Event) -> None:
        drag = self._drag
        if drag is None:
            return
        key, target = drag.panel.key, drag.target
        if not drag.going:
            self._end_drag()
            if drag.twice:
                self.float(key) if drag.panel.mode == "docked" else self.dock(key)
            else:
                self.activate(key)
            return
        x, y = event.x_root, event.y_root
        sorted_only = self._sorts_tabs(drag, x, y)
        self._end_drag()
        if target is not None:
            self.dock(key, target.side, target.beside or None)
        elif drag.window is None and not sorted_only:
            self.float(key, x - min(drag.grip[0], look.px(self, 80)), y - drag.grip[1] - look.px(self, 12))
        else:
            self._tell()

    def _cancel_drag(self) -> None:
        """Escape: everything as it was before the drag."""
        drag = self._drag
        if drag is None:
            return
        if drag.window is not None:
            drag.panel.place_on_screen = drag.window
        elif drag.order:
            group = self._tree.leaf(drag.panel.key)
            group.names, group.active = drag.order, drag.front
            self._refresh()
        self._end_drag()

    def _clear_guides(self, drag: _Drag) -> None:
        for guide in drag.guides:
            self._places.pop(guide, None)
            guide.destroy()
        drag.guides, drag.over = [], ""
        if drag.preview is not None:
            self._put(drag.preview, None)
        drag.target = None

    def _end_drag(self) -> None:
        drag, self._drag = self._drag, None
        if drag is None or not drag.going:
            return
        self._clear_guides(drag)
        if drag.preview is not None:
            self._places.pop(drag.preview, None)
            drag.preview.destroy()
        if drag.chip is not None:
            drag.chip.destroy()
        if drag.window is not None and drag.panel.is_window and look.alive(drag.panel):
            self._set_window(drag.panel)
            self._set_minsize(drag.panel)
        if drag.keys is not None and self.tk.getboolean(self.tk.call("winfo", "exists", drag.keys[0])):
            self.tk.call("bindtags", *drag.keys)
        self.unbind_class(f"TkRadDock{id(self)}", "<Escape>")

    # -- saving ---------------------------------------------------------------------------------------------------------

    def layout(self) -> dict[str, Any]:
        """Where every panel is and how large, as a dictionary that ``json`` can store."""
        panels = {}
        for key in self._tree.names():
            panel = self._panels[key]
            self._note_extents(panel)
            self._note_window(panel)
            panels[key] = {"mode": panel.mode, "before": panel.before, "edge": panel.edge, "extents": list(panel.extents),
                           "window": list(panel.place_on_screen) if panel.place_on_screen is not None else None}
        return {"version": LAYOUT_VERSION, "tree": self._tree.dump(), "panels": panels}

    def restore(self, layout: Any) -> None:
        """Arrange the panels as ``layout()`` recorded. Panels that no longer exist are ignored, new ones stay open at
        the side they were added at, and what is damaged keeps its present value. Data that is no layout at all is a
        ``ValueError`` and changes nothing."""
        if not isinstance(layout, dict) or not isinstance(layout.get("tree"), dict) or not isinstance(layout.get("panels"), dict):
            raise ValueError(f"layout must be a dictionary made by DockArea.layout(), not {str(layout)[:80]!r}")
        if layout.get("version") != LAYOUT_VERSION:
            raise ValueError(f"layout must have version {LAYOUT_VERSION}, not {layout.get('version')!r}")
        self._cancel_drag()
        known = self._tree.names()
        for key in known:
            self._note_extents(self._panels[key])
        tree = _Tree.load(layout["tree"], known)
        with self._keeping_focus():
            if tree is not None:
                self._tree = tree
                for key in known:
                    if key not in tree.names():
                        panel = self._panels[key]
                        self._tree.dock_default(key, panel.side if panel.side in EDGES else "left", panel.extents[0 if panel.side != "top" and panel.side != "bottom" else 1])
            for key, record in layout["panels"].items():
                if key in known and isinstance(record, dict):
                    self._restore_panel(self._panels[key], record)
            self._arrange()
        self._tell()

    def _restore_panel(self, panel: DockPanel, record: dict[str, Any]) -> None:
        if record.get("before") in ("docked", "floating", "auto"):
            panel.before = record["before"]
        if record.get("edge") in EDGES:
            if panel.key == self._out and record["edge"] != panel.edge:
                self._drop_out()
            panel.edge = record["edge"]
        extents = record.get("extents")
        if isinstance(extents, list) and len(extents) == 2:
            panel.extents = [int(_finite(new, 20, 20000, old)) for new, old in zip(extents, panel.extents)]
        window = record.get("window")
        if isinstance(window, list) and len(window) == 4 and all(_finite(part, -100000, 100000, math.inf) != math.inf for part in window):
            left, top, width, height = clamp_window(*(int(part) for part in window), self._screen())
            screen = self._screen()  # all of it, not only a part to take hold of
            panel.place_on_screen = (max(screen[0], min(left, screen[0] + screen[2] - width)), max(screen[1], min(top, screen[1] + screen[3] - height)), width, height)
            if panel.is_window:
                self._set_window(panel)
        if record.get("mode") in MODES:
            panel.mode = record["mode"]

    def _gone(self, event: tk.Event) -> None:
        if event.widget is self:
            for sequence, identifier in self._bindings:
                look.unbind(self._top, sequence, identifier)
            self._bindings = []


_WORDS = {"left": "Left of", "right": "Right of", "top": "Above", "bottom": "Below"}


def _pair(value: Any, name: str) -> tuple[int, int]:
    if not isinstance(value, (tuple, list)) or len(value) != 2 or any(isinstance(part, bool) or not isinstance(part, int) or part < 0 for part in value):
        raise ValueError(f"{name} must be a width and a height, not {value!r}")
    return value[0], value[1]


def _inside(path: str, widget: tk.Misc) -> bool:
    return f"{path}.".startswith(f"{widget}.")


def _holds(box: Box, x: int, y: int) -> bool:
    return box[0] <= x < box[0] + box[2] and box[1] <= y < box[1] + box[3]


def _window_box(window: tk.Wm) -> Box | None:
    """Place and size as ``wm geometry`` sets them: the place is that of the window's frame."""
    match = re.fullmatch(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", str(window.wm_geometry()))
    if match is None or int(match[1]) <= 1:
        return None  # not on the screen yet
    return int(match[3]), int(match[4]), int(match[1]), int(match[2])


__all__ = ["CENTRAL", "DockArea", "DockPanel", "cap_widths", "share_out"]
