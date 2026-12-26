"""Finding the way around a program: Sidebar, Toolbar, Stepper, Pagination, Drawer, CommandPalette and PopupMenu.
Standard library only.

    side = Sidebar(root, [
        "Workspace",                                              # a heading
        NavItem("home", "Home", icon="home"),
        NavItem("mail", "Inbox", icon="mail", badge="12"),
        NavItem("reports", "Reports", icon="chart", items=[NavItem("sales", "Sales"), NavItem("costs", "Costs")]),
    ], title="Acme", value="home")
    side.on_select = show_page                                    # show_page("sales")

    bar = Toolbar(root)
    bar.add_button("save", "Save", save)
    bold = bar.add_toggle("edit", "Edit", set_editing)            # set_editing(True)
    bar.add_spacer()
    bar.add_button("settings", command=settings, tooltip="Settings")

    Stepper(root, ["Account", "Address", "Payment"], current=1)
    pages = Pagination(root, total=340, page_size=20, page=1)
    pages.on_change = load_page

    drawer = Drawer(root, title="Filters")                        # put widgets in drawer.body
    drawer.open()

    CommandPalette(root, [Command("Open file", open_file, icon="folder", shortcut="Ctrl+O", group="File")])   # Ctrl+K

    menu = PopupMenu(button, [MenuItem("Rename", rename, icon="edit", shortcut="F2"), "-",
                              MenuItem("Delete", delete, icon="trash", danger=True)])
    menu.open()                                                   # below the button
    menu.attach(listbox)                                          # and as the context menu of a widget

Every component follows the theme, and what the mouse does the keyboard does too: Tab reaches a component once and
the arrow keys move inside it. A shortcut shown in a menu or the palette is a text; binding the key is up to
the program (``actions.Action`` does both).
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from . import actions as actions
from . import ctl as ctl
from . import icons as icons
from . import look as look
from . import overlay as overlay
from . import paint as paint
from .overlay import FlatButton
from .tooltip import Tooltip

SEPARATOR = "-"
SIDES = ("left", "right", "top", "bottom")
MAX_STEPS = 50
SUBMENU_MS = 160  # how long the pointer rests on an item before its submenu opens
SLIDE_MS = 14
WHEEL = ("<MouseWheel>", "<Button-4>", "<Button-5>")


def _check_icon(name: str) -> None:
    if name and name not in icons.names():
        raise ValueError(f"icon must be the name of an icon, not {name!r}")


def _wheel_step(event: tk.Event) -> int:
    """-1 for up, 1 for down."""
    if event.num in (4, 5):
        return -1 if event.num == 4 else 1
    return -1 if event.delta > 0 else 1


# -- pop-up menu ----------------------------------------------------------------------------------------


@dataclass
class MenuItem:
    """One line of a menu. ``checked`` is a bool or a variable (which choosing the item flips); ``items`` makes it
    open a submenu."""

    text: str
    command: Callable[[], Any] | None = None
    icon: str = ""
    shortcut: str = ""
    checked: Any = None
    enabled: bool = True
    items: Sequence[Any] = ()
    danger: bool = False

    @property
    def on(self) -> bool:
        return ctl.truthy(self.checked.get() if isinstance(self.checked, tk.Variable) else self.checked)


def menu_items(items: Iterable[Any], nested: bool = False) -> list[MenuItem | None]:
    """Menu items from ``MenuItem``, a dict of its fields, ``(text, command, ...)`` or "-" (None: a separator)."""
    found: list[MenuItem | None] = []
    for raw in items:
        if raw == SEPARATOR:
            found.append(None)
            continue
        if isinstance(raw, dict):
            raw = MenuItem(**raw)
        elif isinstance(raw, tuple):
            raw = MenuItem(*raw)
        if not isinstance(raw, MenuItem):
            raise ValueError(f"items must hold MenuItem, dict, tuple or '-', not {raw!r}")
        _check_icon(raw.icon)
        if raw.items:
            if nested:
                raise ValueError(f"items may be nested one level deep: {raw.text!r} is too deep")
            menu_items(raw.items, nested=True)
        found.append(raw)
    return found


class _MenuPanel(ctl.Control):
    """The lines of one menu level."""

    def __init__(self, window: tk.Misc, menu: PopupMenu, items: list[MenuItem | None]) -> None:
        self.menu, self.items, self.active = menu, items, -1
        self.areas: list[overlay.Area] = []
        self.scrolled = 0
        super().__init__(window)
        self._lead = any(item is not None and (item.icon or item.checked is not None) for item in items)
        self._sub = any(item is not None and item.items for item in items)
        for key in ("<Key>",):
            self.listen(key, menu._key)
        self.listen("<Motion>", lambda event: menu._hover(self, self.row_at(event.y)))
        self.listen("<Leave>", lambda _event: menu._hover(self, -1))
        self.listen("<ButtonRelease-1>", lambda event: menu._click(self, self.row_at(event.y)))
        self.listen("<FocusOut>", lambda _event: menu._focus_left())
        for sequence in WHEEL:
            self.listen(sequence, lambda event: self.scroll(_wheel_step(event) * self.px(32)))

    def tops(self) -> list[int]:
        """The top of every line, and the end of the last."""
        found = [self.px(5)]
        for item in self.items:
            found.append(found[-1] + self.px(9 if item is None else 32))
        return found

    def wanted(self) -> tuple[int, int]:
        font, small = self.font(), self.font(0.92)
        text = max((font.measure(item.text) for item in self.items if item is not None), default=0)
        keys = max((small.measure(item.shortcut) for item in self.items if item is not None and item.shortcut), default=0)
        width = 2 * self.px(16) + text + (self.px(26) if self._lead else 0) + (self.px(32) + keys if keys else 0) + (self.px(28) if self._sub else 0)
        return max(self.px(160), width), self.tops()[-1] + self.px(5)

    def row_at(self, y: int) -> int:
        tops = self.tops()
        y += self.scrolled
        return next((index for index, item in enumerate(self.items) if item is not None and tops[index] <= y < tops[index + 1]), -1)

    def scroll(self, pixels: int) -> None:
        most = max(0, self.tops()[-1] + self.px(5) - self.winfo_height())
        self.scrolled = max(0, min(most, self.scrolled + pixels))
        self.invalidate()

    def activate(self, index: int) -> None:
        if index == self.active:
            return
        self.active = index
        if index >= 0:  # keep it in sight when the menu is taller than the screen
            tops, high = self.tops(), self.winfo_height()
            if tops[index] < self.scrolled:
                self.scroll(tops[index] - self.scrolled - self.px(5))
            elif tops[index + 1] > self.scrolled + high > 1:
                self.scroll(tops[index + 1] + self.px(5) - self.scrolled - high)
        self.invalidate()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        overlay.paint_behind(self, self.areas)
        classic = self.classic  # a raised grey panel; the entry under the pointer has the selection colour from side to side
        if classic:
            self.round_rect(0, 0, width, height, self.px(8), fill=palette["window"], relief="raised")
        else:
            self.round_rect(0, 0, width, height, self.px(8), fill=palette["surface"], outline=palette["border"], width=self.px(1))
        tops, font, small = self.tops(), self.font(), self.font(0.92)
        inset, side = self.px(3 if classic else 5), self.px(16)
        for index, item in enumerate(self.items):
            top, bottom = tops[index] - self.scrolled, tops[index + 1] - self.scrolled
            if top < self.px(4) or bottom > height - self.px(4):
                continue
            middle = (top + bottom) / 2
            if item is None:
                self.create_line(inset if classic else self.px(1), round(middle), width - (inset if classic else self.px(1)), round(middle), fill=palette["border"])
                if classic:  # a groove: a light line under the dark one
                    self.create_line(inset, round(middle) + 1, width - inset, round(middle) + 1, fill=palette["surface"])
                continue
            ink = palette["text_disabled"] if not item.enabled else palette["danger"] if item.danger else palette["text"]
            quiet = ink if item.danger or not item.enabled else palette["text_muted"]
            lit = index == self.active and item.enabled
            solid = lit and look.solid(self)  # filled with a strong colour that takes its own ink
            if lit and classic:
                tint, ink = overlay.chosen(self, palette, menu=True)
                quiet = ink
                self.create_rectangle(inset, top, width - inset, bottom, fill=tint, width=0, tags="chosen")
            elif lit:
                if solid:
                    tint, ink = (palette["danger"], palette["accent_text"]) if item.danger else look.chosen(self, palette)
                    quiet = ink
                else:
                    tint = look.blend(self, palette["surface"], palette["danger"], 0.12) if item.danger else palette["surface_alt"]
                self.round_rect(inset, top, width - inset, bottom, self.px(6), fill=tint)
            left, glyph = side, self.px(16)
            if self._lead:
                name = "check" if item.checked is not None and item.on else item.icon
                if name:
                    colour = palette["accent"] if name == "check" and item.checked is not None and item.enabled and not classic and not solid else quiet
                    self.stamp(icons.image(self, name, glyph, colour), left, middle - glyph / 2)
                left += self.px(26)
            self.create_text(left, middle, text=item.text, anchor="w", font=font, fill=ink)
            if item.items:
                self.chevron(width - side - self.px(2), middle, quiet, "right")
            elif item.shortcut:
                self.create_text(width - side, middle, text=item.shortcut, anchor="e", font=small,
                                 fill=quiet if solid else palette["text_muted" if item.enabled else "text_disabled"])
        for more, y, way in ((self.scrolled > 0, self.px(3), "up"), (tops[-1] + self.px(5) - self.scrolled > height, height - self.px(4), "down")):
            if more:
                self.chevron(width / 2, y, palette["text_muted"], way, 3)


class _MenuWindow(look.Popup):
    """The borderless window of one level. A click on the owner of a drop-down is left to the owner."""

    def __init__(self, owner: tk.Misc, on_close: Callable[[], None], keep_on_owner: bool) -> None:
        self.keep_on_owner = keep_on_owner
        self.had_keyboard = False
        super().__init__(owner, on_close)

    def close(self) -> None:
        if not self._closed:
            self.had_keyboard = _inside(str(self.tk.call("focus")), self)
        super().close()

    def _pressed(self, event: tk.Event) -> None:
        if self.keep_on_owner and event.widget is self.owner:
            return
        self.close()


class PopupMenu:
    """A menu that opens below ``owner`` or at a point. ``open`` again closes it, so a button's command can be
    ``menu.open``. Arrow keys move, Enter or Space chooses, Right and Left enter and leave a submenu, a letter jumps to
    the next item that starts with it and Escape closes one level."""

    on_close: Callable[[], Any] | None = None

    def __init__(self, owner: tk.Misc, items: Iterable[Any] = ()) -> None:
        self.owner = owner
        self._items = menu_items(items)
        self._levels: list[tuple[_MenuWindow, _MenuPanel]] = []
        self._timer: str | None = None
        self._before: tk.Misc | None = None
        owner.bind("<Destroy>", self._owner_gone, add="+")

    # -- what is in it ----------------------------------------------------------------------------

    @property
    def items(self) -> list[MenuItem | None]:
        return list(self._items)

    @items.setter
    def items(self, items: Iterable[Any]) -> None:
        self._items = menu_items(items)
        self.close()

    def add(self, text: str, command: Callable[[], Any] | None = None, **options: Any) -> MenuItem:
        """Append an item; the options are the other fields of ``MenuItem``."""
        item = MenuItem(text, command, **options)
        self._items += menu_items([item])
        return item

    def add_separator(self) -> None:
        self._items.append(None)

    def attach(self, widget: tk.Misc) -> None:
        """Open as the context menu of ``widget``: right click, the Menu key and Shift+F10."""
        aqua = widget.tk.call("tk", "windowingsystem") == "aqua"
        widget.bind("<Button-2>" if aqua else "<Button-3>", lambda event: self.open_at(event.x_root, event.y_root), add="+")

        def from_key(_event: tk.Event) -> str:
            self.open_at(widget.winfo_rootx() + look.px(widget, 12), widget.winfo_rooty() + look.px(widget, 12))
            self.move(1)
            return "break"

        for key in ("<Shift-F10>",) if aqua or widget.tk.call("tk", "windowingsystem") == "win32" else ("<Shift-F10>", "<Menu>"):
            widget.bind(key, from_key, add="+")

    # -- opening and closing ------------------------------------------------------------------------

    @property
    def is_open(self) -> bool:
        return bool(self._levels) and self._levels[0][0].is_open

    def open(self, align: str = "left") -> None:
        """Open below the owner (above it when there is no room), or close when it is open."""
        if align not in ("left", "right"):
            raise ValueError(f"align must be left or right, not {align!r}")
        if self.is_open:
            self.close()
            return
        owner, gap = self.owner, look.px(self.owner, 4)
        left, top = owner.winfo_rootx(), owner.winfo_rooty()
        right = left + owner.winfo_width() if align == "right" else None
        self._open_level(self._items, left, top + owner.winfo_height() + gap, right, top - gap, keep_on_owner=True)

    def open_at(self, x: int, y: int) -> None:
        """Open with the top left corner at a place on the screen."""
        self.close()
        self._open_level(self._items, x, y, None, y, keep_on_owner=False)

    def _open_level(self, items: list[MenuItem | None], x: int, y: int, right: int | None, above: int, keep_on_owner: bool,
                    beside: int | None = None) -> None:
        """``right``: where the right edge goes instead; ``above``: the lower edge when there is no room below;
        ``beside``: the right edge when there is no room at the right."""
        if not items or not self.owner.winfo_exists():
            return
        if not self._levels:
            self._before = self._focused()
        depth = len(self._levels)
        window = _MenuWindow(self.owner, lambda: self._closed(depth), keep_on_owner)
        panel = _MenuPanel(window, self, items)
        panel.pack(fill="both", expand=True)
        width, height = panel.wanted()
        wide, high = self.owner.winfo_screenwidth(), self.owner.winfo_screenheight()
        width, height = min(width, wide), min(height, high)
        if right is not None:
            x = right - width
        if x + width > wide and beside is not None:
            x = beside - width
        if y + height > high and above - height >= 0:
            y = above - height
        x, y = max(0, min(x, wide - width)), max(0, min(y, high - height))
        panel.configure(width=width, height=height)

        def cover() -> None:
            panel.areas = overlay.behind(self.owner.winfo_toplevel(), x, y, width, height)
            panel.invalidate()

        cover()
        look.follow(panel, cover)
        self._levels.append((window, panel))
        window.geometry(f"{width}x{height}+{x}+{y}")
        window.deiconify()
        window.lift()
        if depth == 0:
            panel.focus_force()

    def close(self) -> None:
        """Close the menu and its submenu, and give the keyboard back."""
        self._stop_timer()
        if self._levels:
            self._levels[0][0].close()

    def _closed(self, depth: int) -> None:
        """The window of a level has gone: the levels above it go too."""
        levels, self._levels = self._levels, self._levels[:depth]
        for window, _panel in levels[depth + 1:]:
            window.close()
        if depth:
            return
        self._stop_timer()
        before, self._before = self._before, None
        try:
            if levels[0][0].had_keyboard:  # by force: the keyboard left with the window, for the desktop
                (before if before is not None and before.winfo_exists() else self.owner.winfo_toplevel()).focus_force()
        except tk.TclError:
            pass  # the application is going away
        if self.on_close is not None:
            self.on_close()

    def _focused(self) -> tk.Misc | None:
        try:
            return self.owner.focus_get()
        except (KeyError, tk.TclError):
            return None

    def _focus_left(self) -> None:
        """Another window took the keyboard: a menu does not stay behind."""
        def look_again() -> None:
            focus = str(self.owner.tk.call("focus"))
            if self._levels and not any(_inside(focus, window) for window, _panel in self._levels):
                self.close()

        if self._levels:
            look.later(self._levels[0][0], look_again)

    def _owner_gone(self, event: tk.Event) -> None:
        if event.widget is self.owner:
            self._stop_timer()

    # -- moving and choosing ------------------------------------------------------------------------

    def _stop_timer(self) -> None:
        if self._timer is not None:
            look.cancel_later(self.owner, self._timer)
            self._timer = None

    def _hover(self, panel: _MenuPanel, index: int) -> None:
        depth = next((n for n, level in enumerate(self._levels) if level[1] is panel), -1)
        if depth < 0 or index == panel.active or (index < 0 and depth < len(self._levels) - 1):
            return  # on the way to the submenu the item that opened it stays lit
        panel.activate(index)
        self._stop_timer()
        if depth == 0 and index >= 0:
            self._timer = look.later(self.owner, lambda: self._show_submenu(index), SUBMENU_MS)

    def _show_submenu(self, index: int) -> None:
        """Open the submenu of a first-level item, and close another one that is open."""
        self._timer = None
        if not self._levels:
            return
        if len(self._levels) > 1:
            self._levels[1][0].close()
        window, panel = self._levels[0]
        item = panel.items[index]
        if item is None or not item.items or not item.enabled:
            return
        left, top = window.winfo_rootx(), window.winfo_rooty() + panel.tops()[index] - panel.scrolled - panel.px(5)
        self._open_level(menu_items(item.items, nested=True), left + window.winfo_width() + panel.px(2), top, None,
                         top + panel.px(42), keep_on_owner=True, beside=left - panel.px(2))

    def move(self, step: int) -> None:
        """Make the next (1) or the previous (-1) item that can be chosen the active one."""
        if self._levels:
            panel = self._levels[-1][1]
            able = [index for index, item in enumerate(panel.items) if item is not None and item.enabled]
            if able:
                later = [index for index in able if (index > panel.active if step > 0 else index < panel.active or panel.active < 0)]
                self._stop_timer()
                panel.activate((later or able)[0 if step > 0 else -1])

    def _key(self, event: tk.Event) -> str | None:
        if not self._levels:
            return None
        panel, key = self._levels[-1][1], event.keysym
        if key in ("Down", "Up"):
            self.move(1 if key == "Down" else -1)
        elif key in ("Home", "End"):
            panel.active = -1
            self.move(1 if key == "Home" else -1)
        elif key in ("Return", "KP_Enter", "space"):
            self._choose(panel, panel.active)
        elif key == "Right":
            if len(self._levels) == 1 and panel.active >= 0:
                self._enter_submenu(panel.active)
        elif key == "Left" and len(self._levels) > 1 or key == "Escape":
            self._levels[-1][0].close()
        elif key == "Tab":
            self.close()
        elif event.char and event.char.isprintable():
            order = [*range(panel.active + 1, len(panel.items)), *range(panel.active + 1)]
            wanted = event.char.casefold()
            for index in order:
                item = panel.items[index]
                if item is not None and item.enabled and item.text.casefold().startswith(wanted):
                    panel.activate(index)
                    break
        return "break"

    def _enter_submenu(self, index: int) -> None:
        self._stop_timer()
        self._show_submenu(index)
        if len(self._levels) > 1:
            self.move(1)

    def _click(self, panel: _MenuPanel, index: int) -> None:
        self._choose(panel, index)

    def _choose(self, panel: _MenuPanel, index: int) -> None:
        item = panel.items[index] if index >= 0 else None
        if item is None or not item.enabled:
            return
        if item.items:
            self._enter_submenu(index)
            return
        self.close()
        if isinstance(item.checked, tk.Variable):
            item.checked.set(not item.on)
        if item.command is not None:
            item.command()


# -- sidebar ----------------------------------------------------------------------------------------------


@dataclass
class NavItem:
    """An entry of a sidebar. ``value`` identifies it; an entry with ``items`` opens and closes them."""

    value: str
    text: str = ""
    icon: str = ""
    badge: str = ""
    items: Sequence[NavItem] = ()
    enabled: bool = True

    @property
    def caption(self) -> str:
        return self.text or self.value


def nav_items(items: Iterable[Any]) -> list[NavItem | str]:
    """Sidebar entries from ``NavItem`` or a dict of its fields; a plain text is a heading."""
    found: list[NavItem | str] = []
    seen: set[str] = set()

    def convert(raw: Any, nested: bool) -> NavItem:
        item = NavItem(**raw) if isinstance(raw, dict) else raw
        if not isinstance(item, NavItem):
            raise ValueError(f"items must hold NavItem, dict or the text of a heading, not {raw!r}")
        if item.value in seen:
            raise ValueError(f"items must have different values: {item.value!r} is there twice")
        seen.add(item.value)
        _check_icon(item.icon)
        if nested and item.items:
            raise ValueError(f"items may be nested one level deep: {item.value!r} is too deep")
        item.items = [convert(child, True) for child in item.items]
        return item

    for raw in items:
        found.append(raw if isinstance(raw, str) else convert(raw, False))
    return found


@dataclass
class _Row:
    top: int
    bottom: int
    item: NavItem | str
    nested: bool = False


class _SideList(ctl.Control):
    """The drawn entries of a sidebar."""

    default_size = (220, 200)

    def __init__(self, side: Sidebar) -> None:
        self.side = side
        self.over = self.cursor_at = ""
        self.pressed = False
        self.scrolled = 0
        super().__init__(side, state=side.state)
        self.tip = Tooltip(self, self._tip_text, side="right", area=self._tip_area)
        self.flyout = PopupMenu(self)
        self.listen("<Motion>", lambda event: self._hover(event.y))
        self.listen("<Leave>", lambda _event: self._hover(-1))
        self.listen("<ButtonPress-1>", lambda event: self._press(event.y))
        self.listen("<ButtonRelease-1>", self._release)
        self.listen("<FocusIn>", lambda _event: self._start_cursor())
        for key, step in (("<Up>", -1), ("<Down>", 1), ("<Home>", -9999), ("<End>", 9999)):
            self.listen(key, lambda _event, step=step: self._step(step))
        self.listen("<Left>", lambda _event: self._fold(False))
        self.listen("<Right>", lambda _event: self._fold(True))
        for key in ("<Return>", "<KP_Enter>", "<space>"):
            self.listen(key, lambda _event: self._choose(self.cursor_at) or "break")
        for sequence in WHEEL:
            self.listen(sequence, self._wheel)

    # -- layout -------------------------------------------------------------------------------------

    def rows(self) -> list[_Row]:
        found: list[_Row] = []
        y = self.px(6)
        high, gap = self.px(36), self.px(2)
        for item in self.side._items:
            if isinstance(item, str):
                top = y + (self.px(12) if found else 0)
                y = top + self.px(13 if self.side.collapsed else 26)
                found.append(_Row(top, y, item))
                continue
            found.append(_Row(y, y + high, item))
            y += high + gap
            if item.items and item.value in self.side._unfolded and not self.side.collapsed:
                for child in item.items:
                    found.append(_Row(y, y + high, child, True))
                    y += high + gap
        return found

    def entries(self) -> list[_Row]:
        return [row for row in self.rows() if isinstance(row.item, NavItem) and row.item.enabled]

    def row_of(self, value: str) -> _Row | None:
        return next((row for row in self.rows() if isinstance(row.item, NavItem) and row.item.value == value), None)

    def _value_at(self, y: int) -> str:
        y += self.scrolled
        return next((row.item.value for row in self.entries() if row.top <= y < row.bottom), "")  # type: ignore[union-attr]

    def _scroll_to(self, top: int) -> None:
        rows = self.rows()
        most = max(0, (rows[-1].bottom + self.px(6) if rows else 0) - self.winfo_height())
        self.scrolled = max(0, min(most, top))
        self.invalidate()

    def see(self, value: str) -> None:
        row = self.row_of(value)
        if row is not None and self.winfo_height() > 4:
            if row.top < self.scrolled:
                self._scroll_to(row.top - self.px(6))
            elif row.bottom > self.scrolled + self.winfo_height():
                self._scroll_to(row.bottom + self.px(6) - self.winfo_height())

    def _wheel(self, event: tk.Event) -> str:
        self._scroll_to(self.scrolled + _wheel_step(event) * self.px(40))
        return "break"

    # -- the mouse ------------------------------------------------------------------------------------

    def _hover(self, y: int) -> None:
        over = self._value_at(y) if y >= 0 and self.enabled else ""
        if over != self.over:
            self.over = over
            self.configure(cursor="hand2" if over else "")
            self.tip.restart()
            self.invalidate()

    def _press(self, y: int) -> None:
        self.pressed = self.enabled and bool(self._value_at(y))
        self.cursor_at = self._value_at(y) or self.cursor_at
        self.invalidate()

    def _release(self, event: tk.Event) -> None:
        pressed, self.pressed = self.pressed, False
        self.invalidate()
        value = self._value_at(event.y)
        if pressed and value and value == self.cursor_at and 0 <= event.x < self.winfo_width():
            self._choose(value)

    def _tip_text(self) -> str:
        row = self.row_of(self.over) if self.side.collapsed and self.over and not self.flyout.is_open else None
        return row.item.caption if row is not None else ""  # type: ignore[union-attr]

    def _tip_area(self) -> tuple[int, int, int, int]:
        row = self.row_of(self.over)
        return (0, row.top - self.scrolled, self.winfo_width(), row.bottom - row.top) if row is not None else (0, 0, 0, 0)

    # -- the keyboard -----------------------------------------------------------------------------------

    def _start_cursor(self) -> None:
        values = [row.item.value for row in self.entries()]  # type: ignore[union-attr]
        if self.cursor_at not in values:
            shown = self.side._shown_as(self.side.value)
            self.cursor_at = shown if shown in values else values[0] if values else ""

    def _step(self, step: int) -> str:
        values = [row.item.value for row in self.entries()]  # type: ignore[union-attr]
        if self.enabled and values:
            index = values.index(self.cursor_at) + step if self.cursor_at in values else 0
            self.cursor_at = values[max(0, min(index, len(values) - 1))]
            self.see(self.cursor_at)
            self.invalidate()
        return "break"

    def _fold(self, unfold: bool) -> str:
        """Right opens a group, Left closes it, also from inside."""
        row = self.row_of(self.cursor_at) if self.enabled else None
        if row is not None and isinstance(row.item, NavItem):
            if row.item.items:
                if self.side.collapsed:
                    if unfold:
                        self._choose(row.item.value)
                elif (row.item.value in self.side._unfolded) != unfold:
                    self.side.toggle(row.item.value)
            elif row.nested and not unfold:
                self.cursor_at = self.side._parent_of(row.item.value)
                self.side.toggle(self.cursor_at)
        return "break"

    def _choose(self, value: str) -> None:
        row = self.row_of(value) if self.enabled else None
        if row is None or not isinstance(row.item, NavItem) or not row.item.enabled:
            return
        self.tip.hide()
        if not row.item.items:
            self.side._select(value)
        elif self.side.collapsed:
            self.flyout.items = [MenuItem(child.caption, lambda chosen=child.value: self.side._select(chosen), icon=child.icon,
                                          enabled=child.enabled, shortcut=child.badge) for child in row.item.items]
            self.flyout.open_at(self.winfo_rootx() + self.winfo_width() + self.px(4), self.winfo_rooty() + row.top - self.scrolled)
        else:
            self.side.toggle(value)

    # -- drawing ----------------------------------------------------------------------------------------

    def _apply_enabled(self) -> None:
        self.over, self.pressed = "", False
        self.tip.hide()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        folded, font = self.side.collapsed, self.font()
        chosen = self.side._shown_as(self.side.value)
        margin, rows = self.px(10), self.rows()
        for row in rows:
            top, bottom = row.top - self.scrolled, row.bottom - self.scrolled
            if bottom < 0 or top > height:
                continue
            middle, item = (top + bottom) / 2, row.item
            if isinstance(item, str):
                if folded:
                    self.create_line(margin + self.px(6), round(middle), width - margin - self.px(6), round(middle), fill=palette["border"])
                else:
                    small = self.font(0.88, "bold")
                    self.create_text(margin + self.px(10), middle, anchor="w", font=small, fill=self.ink(palette, "text_muted"),
                                     text=ctl.fit_text(small, item, width - 2 * margin - self.px(12)))
                continue
            live, on = self.enabled and item.enabled, item.value == chosen
            back = palette["surface"]
            if on:
                back = palette["accent_soft"] if self.enabled else palette["surface_alt"]
            elif item.value == self.over and live:
                back = palette["surface_alt"] if self.pressed else look.blend(self, palette["surface"], palette["surface_alt"], 0.75)
            ink = palette["text"] if live else palette["text_disabled"]
            quiet = palette["accent"] if on and live else palette["text_muted"] if live else ink
            if look.solid(self):  # the chosen entry has the selection colour; the pointer lights nothing that the desktop did not
                back = palette["surface"] if palette["hover"] == palette["window"] or back == palette["surface"] else palette["hover"]
                if on and live:
                    back, ink = overlay.chosen(self, palette)
                    quiet = ink
                elif on:
                    back = palette["surface_alt"]
            if back != palette["surface"]:
                self.round_rect(margin, top, width - margin, bottom, self.px(6), fill=back)
            glyph = self.px(18)
            left = (width - glyph) // 2 if folded else margin + self.px(10)
            if item.icon and not (row.nested and not folded):
                self.stamp(icons.image(self, item.icon, glyph, quiet), left, middle - glyph / 2)
            elif folded:
                self.create_text(width / 2, middle, text=item.caption[:1].upper(), font=self.font(weight="bold"), fill=quiet)
            if folded:
                if item.badge:
                    self.disc(left + glyph, middle - glyph / 2, self.px(4), fill=self.faded(palette["accent"], palette), outline=back, width=self.px(1))
            else:
                self._draw_rest(item, row.nested, left, width - margin - self.px(10), middle, font, ink, quiet, on, palette)
            if self._focused and item.value == self.cursor_at:
                if look.solid(self) and on and live:  # the accent would not show on the selection colour: a line in the text colour inside
                    gap = self.px(2)
                    self.round_rect(margin + gap, top + gap, width - margin - gap, bottom - gap, 0, outline=ink, width=self.px(1), tags="ring")
                else:
                    self.ring(margin, top, width - margin, bottom, palette, self.px(6))
        if rows and rows[-1].bottom + self.px(6) > height:  # how far the list is scrolled
            total = rows[-1].bottom + self.px(6)
            size = max(self.px(24), round(height * height / total))
            top = round((height - size) * self.scrolled / max(1, total - height))
            self.round_rect(width - self.px(6), top, width - self.px(2), top + size, self.px(2), fill=palette["border"])

    def _draw_rest(self, item: NavItem, nested: bool, left: int, right: int, middle: float, font: Any, ink: str, quiet: str, on: bool,
                   palette: dict[str, str]) -> None:
        """The caption, the badge and the arrow of an entry."""
        if item.icon or nested:
            left += self.px(18 + 10)
        if item.items:
            self.chevron(right - self.px(4), middle, quiet, "down" if item.value in self.side._unfolded else "right", 3.5)
            right -= self.px(18)
        if item.badge:
            small = self.font(0.85, "bold")
            wide = max(self.px(20), small.measure(item.badge) + self.px(12))
            if self.classic and on and self.enabled and item.enabled:  # on the selection colour: the two colours change places
                self.round_rect(right - wide, middle - self.px(10), right, middle + self.px(10), self.px(10), fill=ink)
                self.create_text(right - wide / 2, middle, text=item.badge, font=small, fill=overlay.chosen(self, palette)[0])
            else:
                self.round_rect(right - wide, middle - self.px(10), right, middle + self.px(10), self.px(10),
                                fill=self.faded(palette["accent"], palette) if on else palette["surface_alt"])
                self.create_text(right - wide / 2, middle, text=item.badge, font=small, fill=palette["accent_text"] if on else ink if ink == palette["text_disabled"] else palette["text_muted"])
            right -= wide + self.px(8)
        self.create_text(left, middle, text=ctl.fit_text(font, item.caption, right - left), anchor="w", font=font, fill=ink)


class Sidebar(look.StateOption, look.Watchable, tk.Frame):
    """The navigation at the side of a window. ``value`` is the chosen entry; ``on_select(value)`` runs when the user
    chooses one, ``on_change`` and ``watch`` also when the program does. ``footer`` is a frame below the
    entries for widgets of your own. Collapsed it shows the icons only, with their texts as tooltips.

    Up and Down move through the entries, Enter or Space chooses, Right and Left open and close a group."""

    on_select: Callable[[str], Any] | None = None
    on_collapse: Callable[[bool], Any] | None = None

    def __init__(self, master: tk.Misc, items: Iterable[Any] = (), title: str = "", width: int = 220, collapsed: bool = False,
                 value: str = "", collapsible: bool = True, state: str = "normal", **options: Any) -> None:
        self._items = nav_items(items)
        self._full = ctl.whole(width, "width", 120, 2000)
        self._folded = bool(collapsed)
        self._unfolded: set[str] = set()
        self._value = ""
        self._check_value(value)
        self._init_state(self._check_state(state))
        super().__init__(master, borderwidth=0, highlightthickness=0, **options)
        self._init_watch()
        self.pack_propagate(False)
        self.grid_propagate(False)
        self.header = tk.Frame(self, borderwidth=0)
        self.caption = tk.Label(self.header, text=title, anchor="w", borderwidth=0, padx=0)
        self.fold_button = FlatButton(self.header, icon="menu", icon_size=18, command=self.fold)
        self.list = _SideList(self)
        self.footer = tk.Frame(self, borderwidth=0)
        self.rule = tk.Frame(self, borderwidth=0)
        self.line = tk.Frame(self, borderwidth=0)
        self.collapsible = bool(collapsible)
        self.line.place(relx=1, y=0, anchor="ne", relheight=1, width=look.px(self, 1))
        self.footer.pack(side="bottom", fill="x", padx=look.px(self, 12), pady=look.px(self, 10))
        if title or self.collapsible:
            self.header.pack(side="top", fill="x", padx=look.px(self, 10), pady=(look.px(self, 10), look.px(self, 4)))
        self.list.pack(side="top", fill="both", expand=True, padx=(0, look.px(self, 1)))
        self.footer.bind("<Configure>", lambda _event: self._place_rule(), add="+")
        look.follow(self, self.restyle)
        self.value = value
        self._arrange()
        self.restyle()

    # -- entries -------------------------------------------------------------------------------------

    def _entries(self) -> list[NavItem]:
        """Every entry that can be chosen."""
        found: list[NavItem] = []
        for item in self._items:
            if isinstance(item, NavItem):
                found += item.items or [item]
        return found

    def _parent_of(self, value: str) -> str:
        return next((item.value for item in self._items if isinstance(item, NavItem) and any(child.value == value for child in item.items)), "")

    def _shown_as(self, value: str) -> str:
        """The entry that is lit for ``value``: its group when the entry itself is folded away."""
        parent = self._parent_of(value)
        return parent if parent and (self._folded or parent not in self._unfolded) else value

    def _check_value(self, value: str) -> None:
        if value and value not in {item.value for item in self._entries()}:
            raise ValueError(f"value must be one of the entries, not {value!r}")

    @property
    def items(self) -> list[NavItem | str]:
        return list(self._items)

    @items.setter
    def items(self, items: Iterable[Any]) -> None:
        self._items = nav_items(items)
        self._unfolded &= {item.value for item in self._items if isinstance(item, NavItem)}
        if self._value not in {item.value for item in self._entries()}:
            self._value = ""
        self.list._scroll_to(self.list.scrolled)

    def set_badge(self, value: str, badge: str) -> None:
        """Change the badge of an entry; an empty text removes it."""
        everything = [entry for item in self._items if isinstance(item, NavItem) for entry in (item, *item.items)]
        found = next((item for item in everything if item.value == value), None)
        if found is None:
            raise ValueError(f"value must be one of the entries, not {value!r}")
        found.badge = str(badge)
        self.list.invalidate()

    @property
    def value(self) -> str:
        return self._value

    @value.setter
    def value(self, value: str) -> None:
        self._check_value(value)
        parent = self._parent_of(value)
        if parent:
            self._unfolded.add(parent)
        changed, self._value = value != self._value, value
        self.list.see(value)
        self.list.invalidate()
        if changed:
            self._changed()  # last: the program may rebuild the page

    def _select(self, value: str) -> None:
        """The user chose an entry."""
        self.value = value
        if self.on_select is not None:
            self.on_select(value)

    def toggle(self, value: str) -> None:
        """Open or close the group ``value``."""
        if not any(isinstance(item, NavItem) and item.value == value and item.items for item in self._items):
            raise ValueError(f"value must be an entry with items, not {value!r}")
        self._unfolded ^= {value}
        self.list._scroll_to(self.list.scrolled)

    # -- collapsing ------------------------------------------------------------------------------------

    @property
    def collapsed(self) -> bool:
        return self._folded

    @collapsed.setter
    def collapsed(self, collapsed: Any) -> None:
        if bool(collapsed) != self._folded:
            self.list.tip.hide()
            self._folded = bool(collapsed)
            self._arrange()
            self.list._scroll_to(0)
            self.list.see(self._shown_as(self._value))
            if self.on_collapse is not None:
                self.on_collapse(self._folded)

    def fold(self) -> None:
        """Switch between the full width and the icons only."""
        self.collapsed = not self._folded

    def _arrange(self) -> None:
        super().configure(width=look.px(self, 60 if self._folded else self._full))
        self.caption.pack_forget()
        self.fold_button.pack_forget()
        if self.collapsible:
            self.fold_button.pack(side="top" if self._folded else "right")
        if self.caption.cget("text") and not self._folded:
            self.caption.pack(side="left", fill="x", expand=True, padx=(look.px(self, 10), 0), ipady=look.px(self, 6))

    def _place_rule(self) -> None:
        """A line above the footer once there is something in it."""
        if self.footer.winfo_height() > 1:
            self.rule.place(x=0, y=self.footer.winfo_y() - look.px(self, 10), relwidth=1, height=look.px(self, 1))
        else:
            self.rule.place_forget()

    def _apply_enabled(self) -> None:
        self.list.configure(state=self.state)
        self.fold_button.configure(state=self.state)
        self.restyle()

    def restyle(self) -> None:
        palette = look.colours(self)
        for part in (self, self.header, self.footer):
            tk.Frame.configure(part, background=palette["surface"])
        for part in (self.rule, self.line):
            part.configure(background=palette["border"])
        self.caption.configure(background=palette["surface"], foreground=palette["text" if self.enabled else "text_disabled"],
                               font=look.font(self, factor=1.1, weight="bold"))
        self.fold_button.invalidate()
        self.list.invalidate()


# -- toolbar --------------------------------------------------------------------------------------------------


class _ToolButton(FlatButton):
    """A button of a toolbar: the bar has one Tab stop, and the arrow keys move between its buttons."""

    def __init__(self, bar: Toolbar, **options: Any) -> None:
        self.bar = bar
        self.toggles = bool(options.pop("toggles", False))
        self.hint = ""  # its name in the menu of the buttons that do not fit, when it has no text
        self._own: tuple[str, str, str, str | Callable[[], str]] = ("", "", "", "")  # what a linked action replaces
        super().__init__(bar, **options)
        for key, step in (("<Left>", -1), ("<Right>", 1), ("<Home>", -9999), ("<End>", 9999)):
            self.listen(key, lambda _event, step=step: bar._step(self, step))
        self.listen("<FocusIn>", lambda _event: bar._stop_at(self))

    def invoke(self) -> None:
        if not self.enabled:
            return
        if self.toggles:
            self.checked = not self.checked
            self._changed()
            if self.command is not None:
                self.command(self.checked)  # type: ignore[call-arg]
        else:
            super().invoke()

    def _fit(self) -> None:
        super()._fit()
        self.bar._layout_later()

    def _apply_enabled(self) -> None:
        super()._apply_enabled()
        self.bar._layout_later()

    # -- what ``actions.Action.link_tool`` asks of a tool ----------------------------------------------------

    def set_command(self, command: Callable[[], Any]) -> None:
        """Run ``command`` in place of the button's own. The action calls this once, before it is first applied,
        so what the button was made with is remembered here."""
        tip = getattr(self, "_tkrad_tooltip", None) or Tooltip(self, "")
        self._own = (self.text, self.icon, self.hint, tip._text)
        self.command = lambda *_checked: command()  # a toggle passes its state, and the action keeps its own

    def apply_action(self, action: actions.Action) -> None:
        """Show the action. A button made with a text shows the action's caption. One made with an icon alone stays
        an icon: the caption and the shortcut are its tooltip, and the caption is its name in the menu of the buttons
        that do not fit. Where the action has nothing to say the button shows what it was made with."""
        text, icon, hint, tip = self._own
        caption = actions.split_caption(action.text)[0] if action.text else ""
        keys = actions.describe_shortcut(action.shortcut)
        named = "" if text or not caption else f"{caption} ({keys})" if keys else caption
        self.text = (caption or text) if text else ""
        self.icon = action.image if isinstance(action.image, str) and action.image in icons.names() else icon
        self.hint = caption or hint
        if action.checkable:
            self._checked = action.checked
        self._tkrad_tooltip.set_text(lambda: action.tooltip or named or (tip() if callable(tip) else tip))  # type: ignore[attr-defined]
        self._fit()
        self.invalidate()
        self.set_enabled(action.enabled)

    def alive(self) -> bool:
        """Whether the button still exists: the action drops the link of one that does not."""
        return look.alive(self)


class Toolbar(tk.Frame):
    """A row of buttons. ``add_*`` return what they add. Buttons that do not fit are in the menu behind the three
    dots at the end, the last ones first; widgets of your own always stay in the bar."""

    HEIGHT = 44

    def __init__(self, master: tk.Misc, **options: Any) -> None:
        super().__init__(master, borderwidth=0, highlightthickness=0, **options)
        self._parts: list[tuple[str, tk.Misc | None]] = []
        self._queued = False
        self._stop: _ToolButton | None = None
        self.hidden: list[_ToolButton] = []
        self.more = _ToolButton(self, icon="more", command=self._show_more)
        self.menu = PopupMenu(self.more)
        Tooltip(self.more, "More")
        super().configure(height=look.px(self, self.HEIGHT))
        self.bind("<Configure>", lambda _event: self._layout_later(), add="+")
        look.follow(self, self.restyle)
        self.restyle()

    # -- adding ------------------------------------------------------------------------------------------

    def _add(self, kind: str, widget: tk.Misc | None) -> None:
        self._parts.append((kind, widget))
        if widget is not None:
            widget.bind("<Destroy>", lambda event: self._forget(widget) if event.widget is widget else None, add="+")
        self._layout_later()

    def _forget(self, widget: tk.Misc) -> None:
        self._parts = [part for part in self._parts if part[1] is not widget]
        if self._stop is widget:
            self._stop = None
        self._layout_later()

    def add_button(self, icon: str = "", text: str = "", command: Callable[[], Any] | None = None, tooltip: str = "",
                   state: str = "normal") -> FlatButton:
        """A button with an icon, a text or both. One without a text needs a ``tooltip`` to say what it does."""
        return self._button(icon, text, command, tooltip, state, False)

    def add_toggle(self, icon: str = "", text: str = "", command: Callable[[bool], Any] | None = None, value: bool = False,
                   tooltip: str = "", state: str = "normal") -> FlatButton:
        """A button that stays down until it is pressed again; ``command`` gets the new state."""
        button = self._button(icon, text, command, tooltip, state, True)
        button.checked = value
        return button

    def _button(self, icon: str, text: str, command: Callable[..., Any] | None, tooltip: str, state: str, toggles: bool) -> _ToolButton:
        if not icon and not text:
            raise ValueError("a button needs an icon or a text")
        _check_icon(icon)
        button = _ToolButton(self, icon=icon, text=text, command=command, state=state, toggles=toggles)
        button.hint = tooltip
        if tooltip:
            Tooltip(button, tooltip)
        self._add("button", button)
        return button

    def add_separator(self) -> tk.Frame:
        line = tk.Frame(self, borderwidth=0, background=look.colours(self)["border"])
        self._add("line", line)
        return line

    def add_spacer(self) -> None:
        """Room that pushes what follows to the right; several share what is left."""
        self._add("space", None)

    def add_widget(self, widget: tk.Widget) -> tk.Widget:
        """A widget of your own, made with the toolbar as its master."""
        if widget.master is not self:
            raise ValueError("widget must be created with the toolbar as its master")
        self._add("widget", widget)
        return widget

    # -- layout -------------------------------------------------------------------------------------------

    def _layout_later(self) -> None:
        if not getattr(self, "_queued", True):
            self._queued = True
            look.later(self, self._layout)

    def _wide(self, part: tuple[str, tk.Misc | None]) -> int:
        kind, widget = part
        if kind == "space" or widget is None:
            return 0
        return look.px(self, 1) + 2 * look.px(self, 4) if kind == "line" else widget.winfo_reqwidth()

    def _layout(self) -> None:
        self._queued = False
        gap, side = look.px(self, 4), look.px(self, 6)
        shown = list(self._parts)

        def total() -> int:
            used = [self._wide(part) + gap for part in shown if part[0] != "space"]
            return sum(used) + 2 * side - (gap if used else 0)

        wanted, room = total(), self.winfo_width()
        if int(super().cget("width")) != wanted:
            super().configure(width=wanted)
        self.hidden = []
        extra = 0
        while room > 1 and total() + extra > room:
            last = next((part for part in reversed(shown) if part[0] == "button"), None)
            if last is None:
                break
            shown.remove(last)
            self.hidden.insert(0, last[1])  # type: ignore[arg-type]
            extra = self.more.winfo_reqwidth() + gap
        shown = self._tidy(shown) if self.hidden else shown
        spaces = sum(1 for part in shown if part[0] == "space")
        spare = max(0, room - total() - extra)
        x = side
        for part in self._parts:
            kind, widget = part
            if part not in shown:
                if widget is not None:
                    widget.place_forget()  # type: ignore[union-attr]
                continue
            if kind == "space":
                x += spare // max(1, spaces)
                continue
            wide = self._wide(part)
            if kind == "line":
                widget.place(x=x + gap, rely=0.5, anchor="w", width=look.px(self, 1), height=look.px(self, 20))  # type: ignore[union-attr]
            else:
                widget.place(x=x, rely=0.5, anchor="w")  # type: ignore[union-attr]
            x += wide + gap
        if self.hidden:
            able = "normal" if any(button.enabled for button in self.hidden) else "disabled"
            if self.more.state != able:
                self.more.configure(state=able)
            self.more.place(relx=1, x=-side, rely=0.5, anchor="e")
        else:
            self.menu.close()
            self.more.place_forget()
        self._rove()

    @staticmethod
    def _tidy(shown: list[tuple[str, tk.Misc | None]]) -> list[tuple[str, tk.Misc | None]]:
        """Drop the separators that no longer separate anything."""
        kept: list[tuple[str, tk.Misc | None]] = []
        for part in shown:
            if part[0] == "line" and (not kept or kept[-1][0] != "button" and kept[-1][0] != "widget"):
                continue
            kept.append(part)
        while kept and kept[-1][0] == "line":
            kept.pop()
        return kept

    def _show_more(self) -> None:
        def entry(button: _ToolButton) -> MenuItem:
            name = button.text or button.hint or button.icon.replace("_", " ").capitalize()
            return MenuItem(name, button.invoke, icon=button.icon,
                            checked=button.checked if button.toggles else None, enabled=button.enabled)

        if self.menu.is_open:
            self.menu.close()
            return
        self.menu.items = [entry(button) for button in self.hidden]
        self.menu.open(align="right")

    # -- the keyboard --------------------------------------------------------------------------------------

    def _reachable(self) -> list[_ToolButton]:
        buttons = [widget for kind, widget in self._parts if kind == "button" and widget not in self.hidden]
        return [button for button in (*buttons, *([self.more] if self.hidden else [])) if button.enabled]  # type: ignore[union-attr,misc]

    def _rove(self) -> None:
        """Give one button the Tab stop of the bar."""
        able = self._reachable()
        if self._stop not in able:
            self._stop = able[0] if able else None
        for button in (*(widget for kind, widget in self._parts if kind == "button"), self.more):
            tk.Canvas.configure(button, takefocus=1 if button is self._stop else 0)  # type: ignore[arg-type]

    def _stop_at(self, button: _ToolButton) -> None:
        self._stop = button
        self._rove()

    def _step(self, button: _ToolButton, step: int) -> str:
        able = self._reachable()
        if button in able:
            able[max(0, min(able.index(button) + step, len(able) - 1))].focus_set()
        return "break"

    def restyle(self) -> None:
        super().configure(background=overlay.fill_of(self.master))
        for kind, widget in self._parts:
            if kind == "line":
                widget.configure(background=look.colours(self)["border"])  # type: ignore[union-attr]
            elif kind == "button":
                widget.invalidate()  # type: ignore[union-attr]
        self.more.invalidate()


# -- stepper ----------------------------------------------------------------------------------------------------


class Stepper(ctl.Control):
    """Named steps in a row: a tick on the finished ones, the current one filled, the rest outlined. ``value`` is the
    number of the current step, from 0; the number of steps means that all are done. When the names do not fit,
    only the current one is written.

    With ``interactive=True`` a finished step can be chosen again, with a click or with Left and Right and
    Enter; ``on_select(index)`` runs then."""

    default_size = (480, 40)
    on_select: Callable[[int], Any] | None = None

    def __init__(self, master: tk.Misc, steps: Iterable[str] = ("One", "Two", "Three"), current: int = 0, interactive: bool = False,
                 state: str = "normal", **options: Any) -> None:
        self._steps = self._names(steps)
        self._current = ctl.whole(current, "current", 0, len(self._steps))
        self.interactive = self.focusable = bool(interactive)
        self._over = self._aim = -1
        self._spots: list[tuple[int, int]] = []  # the left and right end of every step, as drawn
        super().__init__(master, state=state, **options)
        self.listen("<Motion>", lambda event: self._hover(self._step_at(event.x)))
        self.listen("<Leave>", lambda _event: self._hover(-1))
        self.listen("<ButtonRelease-1>", lambda event: self._choose(self._step_at(event.x)) if 0 <= event.y < self.winfo_height() else None)
        self.listen("<Left>", lambda _event: self._move(-1))
        self.listen("<Right>", lambda _event: self._move(1))
        for key in ("<Return>", "<KP_Enter>", "<space>"):
            self.listen(key, lambda _event: self._choose(self._aim))

    @staticmethod
    def _names(steps: Iterable[str]) -> list[str]:
        if isinstance(steps, str):
            raise ValueError(f"steps must be a list of names, not {steps!r}")
        names = [str(step) for step in steps]
        if not 1 <= len(names) <= MAX_STEPS:
            raise ValueError(f"steps must hold from 1 to {MAX_STEPS} names, not {len(names)}")
        return names

    @property
    def steps(self) -> list[str]:
        return list(self._steps)

    @steps.setter
    def steps(self, steps: Iterable[str]) -> None:
        self._steps = self._names(steps)
        self._current = min(self._current, len(self._steps))
        self.invalidate()

    @property
    def value(self) -> int:
        return self._current

    @value.setter
    def value(self, current: int) -> None:
        current = ctl.whole(current, "value", 0, len(self._steps))
        if current != self._current:
            self._current, self._aim = current, -1
            self.invalidate()
            self._changed()

    current = value

    def _take_focus(self, event: tk.Event) -> None:
        if self.interactive:
            super()._take_focus(event)

    def _open(self, index: int) -> bool:
        """Whether the user may choose this step."""
        return self.interactive and self.enabled and 0 <= index < self._current

    def _step_at(self, x: int) -> int:
        return next((index for index, (left, right) in enumerate(self._spots) if left <= x < right), -1)

    def _hover(self, index: int) -> None:
        over = index if self._open(index) else -1
        if over != self._over:
            self._over = over
            self.configure(cursor="hand2" if over >= 0 else "")
            self.invalidate()

    def _move(self, step: int) -> str:
        if self.interactive and self.enabled:
            start = self._aim if self._aim >= 0 else self._current
            self._aim = max(0, min(start + step, self._current, len(self._steps) - 1))
            self.invalidate()
        return "break"

    def _choose(self, index: int) -> str:
        if self._open(index):
            self._over = -1
            self.value = index
            if self.on_select is not None:
                self.on_select(index)
        return "break"

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        count, size, gap = len(self._steps), self.px(26), self.px(8)
        font, bold = self.font(), self.font(weight="bold")
        edge, shortest = self.px(3), self.px(24)
        texts = [bold.measure(name) for name in self._steps]

        def wide(names: Sequence[int]) -> int:
            return count * size + sum(texts[index] + gap for index in names) + (count - 1) * (shortest + 2 * gap) + 2 * edge

        named: Sequence[int] = range(count)
        if wide(named) > width:
            named = [self._current] if self._current < count and wide([self._current]) <= width else []
        spare = max(0, width - wide(named))
        line = shortest + (spare // (count - 1) if count > 1 else 0)
        if wide(named) > width and count > 1:  # not even the circles have their room: shorter lines
            line = max(0, (width - 2 * edge - count * size) // (count - 1) - 2 * gap)
            gap = max(0, min(gap, (width - 2 * edge - count * size - (count - 1) * line) // (2 * (count - 1))))
        x, middle, self._spots = edge, height / 2, []
        for index, name in enumerate(self._steps):
            done, now = index < self._current, index == self._current
            left = x
            accent = self.faded(palette["accent_hover" if index == self._over else "accent"], palette)
            if self.classic:  # square marks: a step that is done is a ticked box, the present one has the selection colour, the rest stand out
                box = (x, round(middle - size / 2), x + size, round(middle - size / 2) + size, self.px(6))
                if now and self.enabled:
                    self.round_rect(*box, fill=accent, outline=palette["text"], width=self.px(1))
                elif now:
                    self.round_rect(*box, fill=palette["surface_alt"], relief="sunken")
                else:
                    self.round_rect(*box, fill=palette["surface" if done else "window"], relief="sunken" if done else "raised")
            elif done or now:
                self.disc(x + size / 2, middle, size / 2, fill=accent)
            else:
                self.disc(x + size / 2, middle, size / 2, fill=palette["surface"], outline=palette["border"], width=max(1.5, self.px(3) / 2))
            if done:
                glyph = self.px(14)
                self.stamp(icons.image(self, "check", glyph, self.ink(palette) if self.classic else palette["accent_text"]), x + (size - glyph) / 2, middle - glyph / 2)
            else:
                self.create_text(x + size / 2, middle, text=str(index + 1), font=self.font(0.9, "bold"),
                                 fill=palette["accent_text"] if now and (self.enabled or not self.classic) else self.ink(palette, "text_muted"))
            x += size
            if index in named:
                self.create_text(x + gap, middle, text=name, anchor="w", font=bold if now else font,
                                 fill=self.ink(palette, "text" if done or now else "text_muted"))
                x += gap + (texts[index] if now else font.measure(name))
            self._spots.append((left, x))
            if self._focused and index == (self._aim if self._aim >= 0 else min(self._current, count - 1)):
                self.ring(left - edge, middle - size / 2 - edge, x + edge, middle + size / 2 + edge, palette, size / 2 + edge)
            if index < count - 1:
                slack = texts[index] - font.measure(name) if index in named and not now else 0
                end = x + gap + line + slack
                if line > 0:
                    self.create_line(x + gap, round(middle), end, round(middle), width=self.px(2), fill=accent if done else palette["border"])
                x = end + gap


# -- pagination ---------------------------------------------------------------------------------------------------


def page_numbers(pages: int, page: int, slots: int) -> list[int | None]:
    """The page buttons to show in ``slots`` places; None is an ellipsis. The first, the last and the current page are
    always there, and the number of buttons stays the same while paging, so they do not move."""
    if pages <= slots:
        return list(range(1, pages + 1))
    if slots < 5:
        return [page]
    if page <= slots - 3:
        return [*range(1, slots - 1), None, pages]
    if page > pages - (slots - 3):
        return [1, None, *range(pages - slots + 3, pages + 1)]
    around = slots - 4
    first = page - (around - 1) // 2
    return [1, None, *range(first, first + around), None, pages]


class Pagination(ctl.Control):
    """Previous, numbered pages and next, with "1 to 20 of 340" at the left. ``value`` is the page, from 1. Left and
    Right turn a page, Home and End go to the first and the last. A narrow one shows fewer numbers."""

    default_size = (520, 34)
    MOST = 7  # page buttons at once

    def __init__(self, master: tk.Misc, total: int = 0, page_size: int = 20, page: int = 1, state: str = "normal", **options: Any) -> None:
        self._total = ctl.whole(total, "total", 0)
        self._size = ctl.whole(page_size, "page_size", 1)
        self._page = ctl.whole(page, "page", 1, self.pages)
        self._over: Any = None
        self._down: Any = None
        self._spots: list[tuple[int, int, Any]] = []  # left, right, the page a click there shows
        super().__init__(master, state=state, **options)
        self.listen("<Motion>", lambda event: self._hover(self._spot(event.x)))
        self.listen("<Leave>", lambda _event: self._hover(None))
        self.listen("<ButtonPress-1>", lambda event: self._press(self._spot(event.x)))
        self.listen("<ButtonRelease-1>", self._release)
        for key, move in (("<Left>", -1), ("<Right>", 1), ("<Prior>", -1), ("<Next>", 1), ("<Home>", -10 ** 9), ("<End>", 10 ** 9)):
            self.listen(key, lambda _event, move=move: self._turn(self._page + move))

    @property
    def pages(self) -> int:
        """How many pages there are, at least one."""
        return max(1, -(-self._total // self._size))

    @property
    def value(self) -> int:
        return self._page

    @value.setter
    def value(self, page: int) -> None:
        page = ctl.whole(page, "page", 1, self.pages)
        if page != self._page:
            self._page = page
            self.invalidate()
            self._changed()

    page = value

    @property
    def total(self) -> int:
        return self._total

    @total.setter
    def total(self, total: int) -> None:
        self._total = ctl.whole(total, "total", 0)
        self._keep_page()

    @property
    def page_size(self) -> int:
        return self._size

    @page_size.setter
    def page_size(self, page_size: int) -> None:
        """The first item that is shown stays on the page."""
        first = (self._page - 1) * self._size
        self._size = ctl.whole(page_size, "page_size", 1)
        before, self._page = self._page, first // self._size + 1
        self._keep_page(before)

    def _keep_page(self, before: int | None = None) -> None:
        before = self._page if before is None else before
        self._page = min(self._page, self.pages)
        self.invalidate()
        if self._page != before:
            self._changed()

    @property
    def summary(self) -> str:
        if not self._total:
            return "No items"
        first = (self._page - 1) * self._size
        return f"{first + 1:,} to {min(first + self._size, self._total):,} of {self._total:,}"

    # -- input -----------------------------------------------------------------------------------------------

    def _turn(self, page: int) -> str:
        if self.enabled:
            self.value = max(1, min(page, self.pages))
        return "break"

    def _spot(self, x: int) -> Any:
        """What is at ``x``: ``previous``, ``next``, a page or None."""
        return next((what for left, right, what in self._spots if left <= x < right and self._page_of(what)), None)

    def _page_of(self, what: Any) -> int:
        """The page a button shows, or 0 when there is none that way."""
        page = {"previous": self._page - 1, "next": self._page + 1}.get(what, what) if isinstance(what, str) else what or 0
        return page if 1 <= page <= self.pages else 0

    def _hover(self, what: Any) -> None:
        what = what if self.enabled else None
        if what != self._over:
            self._over = what
            self.configure(cursor="hand2" if what is not None else "")
            self.invalidate()

    def _press(self, what: Any) -> None:
        self._down = what if self.enabled else None
        self.invalidate()

    def _release(self, event: tk.Event) -> None:
        down, self._down = self._down, None
        self.invalidate()
        if down is not None and down == self._spot(event.x) and 0 <= event.y < self.winfo_height():
            self._turn(self._page_of(down))

    def _apply_enabled(self) -> None:
        self._over = self._down = None
        super().configure(cursor="")

    # -- drawing ---------------------------------------------------------------------------------------------

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        font, gap = self.font(), self.px(4)
        size = min(height, self.px(34))
        cell = max(size, font.measure("0" * len(str(self.pages))) + self.px(16))
        label = font.measure(self.summary) + self.px(16)
        arrows = 2 * (size + gap)

        def slots(room: int) -> int:
            return min(self.MOST, max(1, (room - arrows + gap) // (cell + gap)))

        described = slots(width - label) >= min(5, self.pages)
        found = page_numbers(self.pages, self._page, slots(width - label if described else width))
        if described:
            self.create_text(self.px(2), height / 2, text=self.summary, anchor="w", font=font, fill=self.ink(palette, "text_muted"))
        x = width - arrows - len(found) * (cell + gap) + gap
        top, self._spots = (height - size) // 2, []
        start, radius = x, self.px(8)
        for what in ("previous", *found, "next"):
            wide = size if isinstance(what, str) else cell
            on, live = what == self._page, self.enabled and bool(self._page_of(what))
            self._spots.append((x, x + wide, what))
            fill = ""
            if on:
                fill = palette["accent"] if self.enabled else palette["surface_alt"]
            elif live and what == self._over:
                fill = look.blend(self, self.backdrop(), palette["text"], 0.14 if what == self._down else 0.07)
            ink = palette["accent_text"] if on and self.enabled else self.ink(palette)
            if self.classic:  # the page that is shown has the selection colour; a button stands out under the pointer
                if on and self.enabled:
                    fill, ink = overlay.chosen(self, palette)
                    self.round_rect(x, top, x + wide, top + size, radius, fill=fill)
                elif on:
                    self.round_rect(x, top, x + wide, top + size, radius, fill=palette["surface_alt"], relief="sunken")
                elif fill:
                    self.round_rect(x, top, x + wide, top + size, radius, fill=palette["window"], relief="pressed" if what == self._down else "raised")
            elif fill:
                self.round_rect(x, top, x + wide, top + size, radius, fill=fill)
            middle = x + wide / 2
            if isinstance(what, str):
                self.chevron(middle, height / 2, palette["text" if live else "text_disabled"], "left" if what == "previous" else "right")
            elif what is None:
                for step in (-1, 0, 1):
                    self.disc(middle + step * self.px(5), height / 2, max(1.0, self.px(2) / 2), fill=self.ink(palette, "text_muted"))
            else:
                self.create_text(middle, height / 2, text=str(what), font=font, fill=ink)
            x += wide + gap
        self.ring(start, top, x - gap, top + size, palette, radius)


# -- drawer ---------------------------------------------------------------------------------------------------------


def _floats(window: tk.Misc) -> list[tk.Misc]:
    """The open drawers and palette of a window, the top one last. Only that one reacts to Escape and to clicks beside it."""
    return window.__dict__.setdefault("_tkrad_floats", [])


def _inside(path: str, widget: tk.Misc) -> bool:
    """Whether the widget with this path is ``widget`` or in it; ".menu2" is not in ".menu"."""
    return f"{path}.".startswith(f"{widget}.")


def _give_back(before: tk.Misc | None, window: tk.Misc) -> None:
    """The keyboard returns to where it was, or to the window when that widget is gone or hidden."""
    (before if before is not None and look.alive(before) and before.winfo_viewable() else window).focus_set()


class Drawer:
    """A panel that slides over the content of a window from one side. Put widgets in ``body``. Escape, the cross and a
    click outside close it (the click still reaches what it hits), and the keyboard goes back to where it was."""

    on_close: Callable[[], Any] | None = None

    def __init__(self, master: tk.Misc, side: str = "right", size: int = 360, title: str = "", animated: bool = True) -> None:
        if side not in SIDES:
            raise ValueError(f"side must be one of {', '.join(SIDES)}, not {side!r}")
        self.side, self.size, self.animated = side, ctl.whole(size, "size", 80, 10000), bool(animated)
        self.window = master.winfo_toplevel()
        self._open = False
        self._shown = 0.0  # how far it is out, from 0 to 1
        self._job: str | None = None
        self._outside = False
        self._before: tk.Misc | None = None
        self._bindings: list[tuple[str, str]] = []
        self.panel = tk.Frame(self.window, borderwidth=0, highlightthickness=0)
        self.line = tk.Frame(self.panel, borderwidth=0)
        self.header = tk.Frame(self.panel, borderwidth=0)
        self.caption = tk.Label(self.header, text=title, anchor="w", borderwidth=0, padx=0)
        self.close_button = FlatButton(self.header, icon="close", command=self.close)
        self.body = tk.Frame(self.panel, borderwidth=0)
        pad = look.px(master, 20)
        self.close_button.pack(side="right")
        self.caption.pack(side="left", fill="x", expand=True)
        self.header.pack(side="top", fill="x", padx=(pad, look.px(master, 12)), pady=(look.px(master, 14), look.px(master, 10)))
        self.body.pack(side="top", fill="both", expand=True, padx=pad, pady=(0, pad))
        thick = look.px(master, 1)
        self.line.place(**{  # the edge towards the content
            "right": {"x": 0, "y": 0, "width": thick, "relheight": 1}, "left": {"relx": 1, "anchor": "ne", "width": thick, "relheight": 1},
            "top": {"rely": 1, "anchor": "sw", "height": thick, "relwidth": 1}, "bottom": {"x": 0, "y": 0, "height": thick, "relwidth": 1}}[side])
        self.panel.bind("<Destroy>", self._gone, add="+")
        look.follow(self.panel, self.restyle)
        self.restyle()

    @property
    def title(self) -> str:
        return str(self.caption.cget("text"))

    @title.setter
    def title(self, title: str) -> None:
        self.caption.configure(text=title)

    @property
    def is_open(self) -> bool:
        return self._open

    def restyle(self) -> None:
        palette = look.colours(self.panel)
        classic, back = overlay.classic(self.panel), look.ground(self.panel, palette)
        for part in (self.panel, self.header, self.body, self.caption):
            part.configure(background=back)
        self.caption.configure(foreground=palette["text"], font=look.font(self.panel, factor=1.2, weight="bold"))
        pad, near, small = (look.px(self.panel, value) for value in (20, 12, 3))
        if classic:  # the title of a window above it: a navy bar in Windows 95, a yellow tab in BeOS
            bar, ink = overlay.title_colours(self.panel, palette)
            tab = paint.shape_of(self.panel).name == "beos"
            self.header.configure(background=back if tab else bar)
            self.caption.configure(background=bar, foreground=ink, font=look.font(self.panel, weight="bold"), padx=near, pady=small)
            self.caption.pack_configure(expand=not tab, fill="both")
            self.close_button.pack_configure(padx=small, pady=small)
            self.header.pack_configure(padx=small, pady=(small, near))
        else:
            self.caption.configure(padx=0, pady=0)
            self.caption.pack_configure(expand=True, fill="x")
            self.close_button.pack_configure(padx=0, pady=0)
            self.header.pack_configure(padx=(pad, near), pady=(look.px(self.panel, 14), look.px(self.panel, 10)))
        self.close_button.kind = "soft" if classic else "ghost"  # a small raised button on the bar of the title
        self.close_button.configure(width=look.px(self.panel, 24 if classic else 34), height=look.px(self.panel, 24 if classic else 34))
        self.line.configure(background=palette["text" if classic else "border"])
        self.close_button.invalidate()

    def open(self) -> None:
        """Slide the panel in and give it the keyboard."""
        if self._open or not self.panel.winfo_exists():
            return
        self._open, self._outside = True, False
        try:
            self._before = self.window.focus_get()
        except KeyError:
            self._before = None
        for sequence, handler in (("<Escape>", lambda _event: self.close() if self._on_top() else None), ("<ButtonPress>", self._pressed),  # with a number it would hide the binding of an open drop-down
                                  ("<ButtonRelease-1>", self._released), ("<Configure>", self._resized)):
            self._bindings.append((sequence, self.window.bind(sequence, handler, add="+")))
        _floats(self.window).append(self.panel)
        self._put()
        self.panel.lift()
        self.close_button.focus_set()
        self._slide()

    def close(self) -> None:
        if not self._open:
            return
        self._open = False
        self._unbind()
        before, self._before = self._before, None
        try:
            focus = str(self.window.tk.call("focus"))
            if _inside(focus, self.panel):
                _give_back(before, self.window)
        except tk.TclError:
            pass
        self._slide()
        if self.on_close is not None:
            self.on_close()

    def toggle(self) -> None:
        self.close() if self._open else self.open()

    def _unbind(self) -> None:
        if self.panel in _floats(self.window):
            _floats(self.window).remove(self.panel)
        for sequence, identifier in self._bindings:
            look.unbind(self.window, sequence, identifier)
        self._bindings = []

    def _on_top(self) -> bool:
        return _floats(self.window)[-1:] == [self.panel]

    # -- moving --------------------------------------------------------------------------------------------------

    def _slide(self) -> None:
        self._stop()
        target = 1.0 if self._open else 0.0
        distance = target - self._shown
        self._shown = target if not self.animated or abs(distance) < 0.02 else self._shown + distance * 0.35
        if self._shown <= 0:
            self.panel.place_forget()
            return
        self._put()
        if self._shown != target:
            self._job = look.later(self.panel, self._slide, SLIDE_MS)

    def _put(self) -> None:
        flat = self.side in ("left", "right")
        room = self.window.winfo_width() if flat else self.window.winfo_height()
        size = min(look.px(self.window, self.size), room) if room > 1 else look.px(self.window, self.size)
        away = round(size * (1 - self._shown))
        places = {"right": {"relx": 1, "x": away, "rely": 0, "anchor": "ne"}, "left": {"x": -away, "rely": 0, "anchor": "nw"},
                  "bottom": {"rely": 1, "y": away, "relx": 0, "anchor": "sw"}, "top": {"y": -away, "relx": 0, "anchor": "nw"}}
        self.panel.place(**places[self.side], **({"width": size, "relheight": 1} if flat else {"height": size, "relwidth": 1}))

    def _stop(self) -> None:
        if self._job is not None:
            look.cancel_later(self.panel, self._job)
            self._job = None

    def _resized(self, event: tk.Event) -> None:
        if event.widget is self.window:
            self._put()

    # -- a click outside ------------------------------------------------------------------------------------------

    def _pressed(self, event: tk.Event) -> None:
        self._outside = event.num == 1 and self._on_top() and isinstance(event.widget, tk.Misc) and not f"{event.widget}.".startswith(f"{self.panel}.")

    def _released(self, _event: tk.Event) -> None:
        """Close on the release, after a button that was hit has run: its ``toggle`` must find the drawer open."""
        outside, self._outside = self._outside, False
        if outside:
            self.close()

    def _gone(self, event: tk.Event) -> None:
        if event.widget is self.panel:
            self._stop()
            self._open = False
            self._unbind()

    def destroy(self) -> None:
        self.panel.destroy()


# -- command palette ---------------------------------------------------------------------------------------------------


@dataclass
class Command:
    """Something the palette can run. ``shortcut`` is shown at the right, ``group`` is the heading it is listed under."""

    name: str
    callback: Callable[[], Any]
    icon: str = ""
    shortcut: str = ""
    group: str = ""


def fuzzy(query: str, text: str) -> tuple[float, list[int]] | None:
    """How well the letters of ``query`` are found in ``text`` in their order: a score and the positions, or None. A run of
    letters and the start of a word count more. Spaces in the query are ignored."""
    wanted = [char for char in query.casefold() if not char.isspace()]
    folded = [(part, index) for index, char in enumerate(text) for part in char.casefold()]  # "ß" folds into two letters
    low, origin = [part for part, _index in folded], [index for _part, index in folded]
    if not wanted:
        return 0.0, []
    best: tuple[float, list[int]] | None = None
    for start in (index for index, char in enumerate(low) if char == wanted[0]):
        score, places, at = 0.0, [], start
        for char in wanted:
            while at < len(low) and low[at] != char:
                at += 1
            if at == len(low):
                break
            here = origin[at]
            word = here == 0 or not text[here - 1].isalnum() or (text[here].isupper() and text[here - 1].islower())
            score += 1 + (4 if places and places[-1] == at - 1 else 0) + (3 if word else 0)
            places.append(at)
            at += 1
        if len(places) < len(wanted):
            break  # a later start has even fewer letters to choose from
        score -= start * 0.05 + (places[-1] - places[0]) * 0.1 + len(text) * 0.01
        if best is None or score > best[0]:
            best = score, list(dict.fromkeys(origin[place] for place in places))
    return best


class _PaletteList(ctl.Control):
    """The commands that match, under the search field, which keeps the keyboard."""

    focusable = False

    def __init__(self, master: tk.Misc, palette: CommandPalette) -> None:
        self.owner = palette
        self.lines: list[tuple[int, int, Any, list[int]]] = []  # top, bottom, a Command or a heading, the letters that match
        self.active = 0
        self.scrolled = 0
        super().__init__(master)
        self.listen("<Motion>", lambda event: self._hover(event.y))
        self.listen("<ButtonRelease-1>", lambda event: palette._run(self.at(event.y)))
        for sequence in WHEEL:
            self.listen(sequence, self._wheel)

    def _take_focus(self, _event: tk.Event) -> None:
        """The search field keeps the keyboard."""

    @property
    def commands(self) -> list[Command]:
        return [line[2] for line in self.lines if isinstance(line[2], Command)]

    def fill(self, query: str) -> None:
        found: list[tuple[Any, list[int]]] = []
        if query.strip():
            rated = [(result, command) for command in self.owner.commands if (result := fuzzy(query, command.name)) is not None]
            rated.sort(key=lambda pair: -pair[0][0])
            found = [(command, result[1]) for result, command in rated]
        else:
            groups = list(dict.fromkeys(command.group for command in self.owner.commands))
            for group in groups:
                found += [(group, [])] if group else []
                found += [(command, []) for command in self.owner.commands if command.group == group]
        self.lines, y = [], self.px(6)
        for what, places in found:
            high = self.px(38 if isinstance(what, Command) else 30)
            self.lines.append((y, y + high, what, places))
            y += high
        self.active = self.scrolled = 0
        self.invalidate()

    @property
    def tall(self) -> int:
        return self.lines[-1][1] + self.px(6) if self.lines else self.px(72)

    def at(self, y: int) -> int:
        """The number of the command at ``y``, or -1."""
        shown = [line for line in self.lines if isinstance(line[2], Command)]
        return next((index for index, line in enumerate(shown) if line[0] <= y + self.scrolled < line[1]), -1)

    def _hover(self, y: int) -> None:
        index = self.at(y)
        self.configure(cursor="hand2" if index >= 0 else "")
        if index >= 0 and index != self.active:
            self.active = index
            self.invalidate()

    def _wheel(self, event: tk.Event) -> str:
        self._scroll_to(self.scrolled + _wheel_step(event) * self.px(38))
        return "break"

    def _scroll_to(self, top: int) -> None:
        self.scrolled = max(0, min(self.tall - self.winfo_height(), top))
        self.invalidate()

    def move(self, step: int) -> None:
        shown = [line for line in self.lines if isinstance(line[2], Command)]
        if not shown:
            return
        self.active = (self.active + step) % len(shown)
        top, bottom = shown[self.active][:2]
        if top - self.px(36) < self.scrolled:
            self._scroll_to(top - self.px(36))  # with its heading
        elif bottom + self.px(6) > self.scrolled + self.winfo_height():
            self._scroll_to(bottom + self.px(6) - self.winfo_height())
        self.invalidate()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        font, bold = self.font(), self.font(weight="bold")
        if not self.lines:
            self.create_text(width / 2, height / 2, text="No command found", font=font, fill=palette["text_muted"])
            return
        side, glyph, number = self.px(8), self.px(18), -1
        for top, bottom, what, places in self.lines:
            command = isinstance(what, Command)
            number += command
            top, bottom = top - self.scrolled, bottom - self.scrolled
            if bottom < 0 or top > height:
                continue
            middle = (top + bottom) / 2
            if not command:
                self.create_text(side + self.px(10), middle + self.px(3), text=what, anchor="w", font=self.font(0.88, "bold"), fill=palette["text_muted"])
                continue
            on = number == self.active
            fill, ink = (*overlay.chosen(self, palette), ) if on and look.solid(self) else (palette["accent_soft"], "")
            if on:
                self.round_rect(side, top, width - side, bottom, self.px(8), fill=fill)
            left, right = side + self.px(10), width - side - self.px(10)
            if what.icon:
                self.stamp(icons.image(self, what.icon, glyph, ink or palette["accent" if on else "text_muted"]), left, middle - glyph / 2)
            left += glyph + self.px(10)
            if what.shortcut:
                small = self.font(0.88)
                self.create_text(right, middle, text=what.shortcut, anchor="e", font=small, fill=ink or palette["text_muted"])
                right -= small.measure(what.shortcut) + self.px(12)
            self._write(left, right, middle, what.name, set(places), font, bold, {**palette, "text": ink, "accent": ink} if ink else palette)

    def _write(self, left: float, right: float, middle: float, name: str, places: set[int], font: Any, bold: Any, palette: dict[str, str]) -> None:
        """The name with the letters that match in bold."""
        if not places or bold.measure(name) > right - left:
            self.create_text(left, middle, text=ctl.fit_text(font, name, int(right - left)), anchor="w", font=font, fill=palette["text"])
            return
        start = 0
        for end in range(1, len(name) + 1):
            if end == len(name) or (end in places) != (start in places):
                piece, used = name[start:end], bold if start in places else font
                self.create_text(left, middle, text=piece, anchor="w", font=used, fill=palette["accent" if start in places else "text"])
                left += used.measure(piece)
                start = end


class CommandPalette:
    """A search field over the window that finds a command by a few of its letters and runs it. ``shortcut`` (Ctrl+K)
    opens it anywhere in the window of ``root``, also from a text field, which would delete the rest of the line.
    Up and Down move, Enter runs, Escape or a click outside closes."""

    WIDTH, ROWS = 560, 8

    def __init__(self, root: tk.Misc, commands: Iterable[Any] = (), shortcut: str = "<Control-k>", placeholder: str = "Type a command") -> None:
        self.window = root.winfo_toplevel()
        self.commands: list[Command] = []
        self.set_commands(commands)
        self.placeholder = placeholder
        self.panel: tk.Frame | None = None
        self._bindings: list[tuple[str, str]] = []
        self._before: tk.Misc | None = None
        self._tag = f"TkraftPalette{id(self)}"
        self._handler = ""
        self._shortcut = shortcut
        if shortcut:
            self._handler = self.window.bind_class(self._tag, shortcut, self._shortcut_pressed)
            self.window.bindtags((self._tag, *self.window.bindtags()))
            self.window.bind("<FocusIn>", self._claim, add="+")
            self._claim_widget(self._focused())
        self.window.bind("<Destroy>", self._gone, add="+")
        look.follow(self.window, self._restyle)

    def set_commands(self, commands: Iterable[Any]) -> None:
        """The commands from now on: ``Command`` or a dict of its fields."""
        found = [Command(**raw) if isinstance(raw, dict) else raw for raw in commands]
        for command in found:
            if not isinstance(command, Command):
                raise ValueError(f"commands must hold Command or dict, not {command!r}")
            if not callable(command.callback):
                raise ValueError(f"callback of {command.name!r} must be a function, not {command.callback!r}")
            _check_icon(command.icon)
        self.commands = found
        if getattr(self, "panel", None) is not None:
            self._refill()

    # -- the shortcut ---------------------------------------------------------------------------------------------------

    def _claim(self, event: tk.Event) -> None:
        self._claim_widget(event.widget)

    def _claim_widget(self, widget: Any) -> None:
        """Hear the shortcut before the widget does: Tk's own Ctrl+K in a text deletes to the end of the line."""
        if isinstance(widget, tk.Misc) and self._tag not in widget.bindtags():
            widget.bindtags((self._tag, *widget.bindtags()))

    def _shortcut_pressed(self, _event: tk.Event) -> str:
        self.toggle()
        return "break"

    def _focused(self) -> tk.Misc | None:
        try:
            return self.window.focus_get()
        except (KeyError, tk.TclError):
            return None

    # -- opening and closing ----------------------------------------------------------------------------------------------

    @property
    def is_open(self) -> bool:
        return self.panel is not None

    def toggle(self) -> None:
        self.close() if self.is_open else self.open()

    def open(self) -> None:
        if self.panel is not None or not self.window.winfo_exists():
            return
        self._before = self._focused()
        window = self.window

        def px(value: int) -> int:
            return look.px(window, value)

        self.panel = tk.Frame(window, borderwidth=0, highlightthickness=0)
        self.sheet = overlay.Sheet(self.panel, radius=12, shadow=6)
        self._field: look.Backing | None = None  # the box that the entry lies in, in a classic style
        inside = self.sheet.pad + px(1)
        self.top = tk.Frame(self.panel, borderwidth=0)
        self.variable = tk.StringVar(self.panel)
        self.icon = tk.Label(self.top, borderwidth=0)
        self.entry = tk.Entry(self.top, textvariable=self.variable, relief="flat", borderwidth=0, highlightthickness=0)
        self._hint = look.Hint(self.entry, self.variable, self.placeholder)
        self.rule = tk.Frame(self.panel, borderwidth=0, height=px(1))
        self.list = _PaletteList(self.panel, self)
        self.icon.pack(side="left", padx=(px(6), px(10)))
        self.entry.pack(side="left", fill="x", expand=True)
        self.top.pack(side="top", fill="x", padx=inside + px(12), pady=(inside + px(12), px(12)))
        self.rule.pack(side="top", fill="x", padx=inside)
        self.list.pack(side="top", fill="both", expand=True, padx=inside, pady=(0, inside + px(6)))
        for key, action in (("<Down>", lambda: self.list.move(1)), ("<Up>", lambda: self.list.move(-1)), ("<Escape>", self.close),
                            ("<Return>", lambda: self._run(self.list.active)), ("<KP_Enter>", lambda: self._run(self.list.active)),
                            ("<Tab>", lambda: self.list.move(1)), ("<Shift-Tab>", lambda: self.list.move(-1))):
            self.entry.bind(key, lambda _event, action=action: action() or "break")
        look.trace(self.panel, self.variable, self._refill)
        self.panel.bind("<Configure>", lambda event: self._cover() if event.widget is self.panel else None, add="+")
        for sequence, handler in (("<ButtonPress>", self._pressed), ("<Configure>", self._resized)):
            self._bindings.append((sequence, window.bind(sequence, handler, add="+")))
        _floats(window).append(self.panel)
        self._restyle()
        self._refill()
        self.panel.lift()
        self.entry.focus_set()

    def close(self) -> None:
        panel, self.panel = self.panel, None
        if panel is None:
            return
        self._unbind()
        _floats(self.window).remove(panel)
        before, self._before = self._before, None
        panel.destroy()
        _give_back(before, self.window)

    def _unbind(self) -> None:
        for sequence, identifier in self._bindings:
            look.unbind(self.window, sequence, identifier)
        self._bindings = []

    def _pressed(self, event: tk.Event) -> None:
        if self.panel is not None and isinstance(event.widget, tk.Misc) and not f"{event.widget}.".startswith(f"{self.panel}."):
            self.close()

    def _resized(self, event: tk.Event) -> None:
        if event.widget is self.window:
            self._put()

    def _gone(self, event: tk.Event) -> None:
        if event.widget is self.window:
            self.panel, self._bindings = None, []
            if self._handler:
                self.window.unbind_class(self._tag, self._shortcut)
                self._handler = ""

    def _run(self, index: int) -> None:
        commands = self.list.commands
        if 0 <= index < len(commands):
            self.close()
            commands[index].callback()

    # -- looks --------------------------------------------------------------------------------------------------------------

    def _refill(self) -> None:
        self.list.fill(self.variable.get())
        self._put()

    def _put(self) -> None:
        if self.panel is None:
            return
        window, pad = self.window, self.sheet.pad
        wide, high = window.winfo_width(), window.winfo_height()
        width = min(look.px(window, self.WIDTH), wide - look.px(window, 32)) + 2 * pad
        top = max(0, round(high * 0.12) - pad)
        font = look.font(window, factor=1.15)
        head = font.metrics("linespace") + 2 * look.px(window, 12) + look.px(window, 9) + 2 * (pad + look.px(window, 1))
        rows = min(self.list.tall, look.px(window, 38 * self.ROWS + 12), high - top - head)
        self.panel.place(relx=0.5, y=top, anchor="n", width=max(width, 4 * pad), height=head + max(rows, look.px(window, 50)))

    def _cover(self) -> None:
        if self.panel is not None:
            self.sheet.cover(overlay.behind(self.window, self.panel.winfo_rootx(), self.panel.winfo_rooty(), self.panel.winfo_width(),
                                            self.panel.winfo_height(), [self.panel]))

    def _restyle(self) -> None:
        if self.panel is None:
            return
        palette = look.colours(self.window)
        classic = overlay.classic(self.window)
        panel = overlay.panel(self.window, palette)
        back = palette["surface"]  # what is typed in is white in every style; around it a classic style has its grey
        self.panel.configure(background=panel)
        for part in (self.top, self.icon):
            part.configure(background=back)
        if classic and self._field is None:
            self._field = look.Backing(self.top, 0)
        elif not classic and self._field is not None:
            self._field.destroy()
            self._field = None
        if self._field is not None:
            self._field.paint(back, "")
        edge = look.px(self.window, 5) if classic else 0
        self.icon.pack_configure(pady=edge)
        self.entry.pack_configure(pady=edge, padx=(0, edge))
        self.sheet.paint(panel, palette["border"], "raised")
        self._cover()
        self.rule.configure(background=panel if classic else palette["border"])
        self.icon.configure(image=icons.image(self.window, "search", look.px(self.window, 18), palette["text_muted"]))
        font = look.font(self.window, factor=1.15)
        self.entry.configure(background=back, foreground=palette["text"], insertbackground=palette["text"], font=font,
                             selectbackground=palette["accent"], selectforeground=palette["accent_text"])
        self._hint.restyle(back, palette["text_disabled"], font)
        self.list.invalidate()


__all__ = ["Command", "CommandPalette", "Drawer", "MenuItem", "NavItem", "Pagination", "PopupMenu", "Sidebar", "Stepper", "Toolbar",
           "fuzzy", "page_numbers"]
