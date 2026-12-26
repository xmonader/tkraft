"""Ribbon: tabs across the top of a window, each with named groups of commands. Standard library only.

    bar = Ribbon(root)
    bar.pack(fill="x")
    home = bar.add_tab("Home")
    clip = home.add_group("Clipboard", icon="copy")
    clip.add_split("Paste", paste, [("Paste as text", paste_text)], icon="copy", large=True)
    clip.add_button("Cut", cut, icon="close")
    clip.add_button(action=copy_action, icon="copy")                  # an actions.Action: text, state and check mark follow it
    font = home.add_group("Font", icon="bold")
    font.add_toggle("Bold", set_bold, icon="bold", variable=bold)     # set_bold(True)
    font.add_widget(ttk.Combobox(font, values=families))              # any widget, made with the group as its master
    font.add_gallery("Styles", [Choice("h1", "Heading"), Choice("p", "Text")], apply_style)
    picture = bar.add_tab("Picture", colour="warning", visible=False) # picture.show(select=True) when a picture is chosen
    bar.quick.add_button("Save", save, icon="save")
    bar.on_change = page_changed                                      # the name of the tab

    +--------------------------------------------------------------+
    | [save] [undo]                                                |   quick access: there once it has a command
    +--------------------------------------------------------------+
    |  Home   Insert   View   |Picture|                          ^ |   the tabs, and the arrow that folds the ribbon
    +--------------------------------------------------------------+
    | [ Paste ] Cut          | B I U          | (a) (b) (c) (d) ^v |   the band: the groups of the current tab
    |     v     Copy         | Font: [      ] |                 =  |
    |  Clipboard             |     Font       |      Styles        |
    +--------------------------------------------------------------+

The parts. ``Ribbon`` owns the current tab, whether it is folded, what is open over the page, the key tips and the layout. A
``RibbonTab`` owns its text, its colour, whether it is visible and its groups. A ``RibbonGroup`` owns its commands and knows
how wide they are at each size. A command owns its text, its state and its value.

Too little width. Every group starts at full size. While the groups do not fit, these steps are taken, each of them from the
last group to the first, until they do: 1. large commands become small ones, which stand in columns of three, and a gallery shows
half its columns; 2. small commands become icons (one without an icon keeps its text), and a gallery becomes a button;
3. the whole group becomes one button that opens it in a panel. A step that would not save anything is left out for that
group. Groups that have no room even as a button are in the menu ``More`` at the end. The layout depends on the width alone, so
growing back restores every step in the opposite order.

Folding. A double click on a tab, Ctrl+F1, the arrow at the right or ``folded = True`` leaves only the tabs. A click on a tab
then opens its band over the page, without moving it. A command, Escape, a click elsewhere or the same tab closes it.

The keyboard. Tab reaches the quick access, the tabs, the commands and then the widgets of your own. Left and Right change the
tab, Down or Enter goes to the commands, the arrow keys, Home and End move between those, Up from the first row goes back.
Alt+Down opens a menu or a gallery. Escape goes back one step and in the end to the page. A click leaves the keyboard where it is.

Key tips. Alt pressed alone, or F10, shows a letter on each tab and a digit on each quick command; the letter opens the tab and shows
the letters of its commands; the next one runs a command, opens a menu or a group. Escape goes back one step. Alt with the letter of a tab goes
there directly, unless the program binds that key itself. ``key`` chooses the letters (up to three); the others come from the text. A
``window.MenuBar`` uses Alt and F10 for itself, so a window should have one or the other.

Events. ``on_change(name)`` and ``<<RibbonTabChanged>>`` when another tab is current, ``on_fold(folded)`` and ``<<RibbonFolded>>`` when
it was folded or unfolded, by the user or by the program. Opening a tab over the page is neither.

The band, the groups and the panel are children of the window the ribbon is in: only so can they lie over the page and can one widget be
now in the band and now in a panel. They go when the ribbon goes. The ribbon has to stay in the window it was made in. Its ``state``
covers the tabs and the commands; a widget of your own keeps the state you give it.
"""

from __future__ import annotations

import string
import tkinter as tk
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from . import actions as actions
from . import ctl as ctl
from . import fieldbox as fieldbox
from . import look as look
from . import navigation as navigation
from . import overlay as overlay
from . import press as press
from . import window as windows
from .navigation import MenuItem, PopupMenu, _inside
from .press import Option, flag, handler, icon_name, words
from .tooltip import Tooltip

FULL, SMALL, ICONS, BUTTON, HIDDEN = range(5)  # the sizes of a group; HIDDEN: listed in the menu at the end
ROWS = 3
KINDS = ("button", "toggle", "menu", "split")
MAX_COLUMNS = 20
DROP_ROWS = 8  # how many rows the list of a gallery shows before it scrolls
MEASURED = 200  # how many choices decide how wide a cell is
KEYS = string.ascii_uppercase + string.digits
Box = tuple[int, int, int, int]


# -- two rules without a widget -------------------------------------------------------------------------------------


def fit_levels(widths: Sequence[Sequence[int]], room: int, gap: int = 0) -> list[int]:
    """The size of each group (``FULL``, ``SMALL``, ``ICONS`` or ``BUTTON``) so that they fit in ``room``. ``widths`` holds, for each
    group, its width at the four sizes. See the module text for the order."""
    levels = [FULL] * len(widths)
    total = sum(sizes[FULL] for sizes in widths) + gap * max(0, len(widths) - 1)
    for stage in (SMALL, ICONS, BUTTON):
        for index in range(len(widths) - 1, -1, -1):
            if total <= room:
                return levels
            saved = widths[index][levels[index]] - widths[index][stage]
            if saved > 0:
                levels[index] = stage
                total -= saved
    return levels


def assign_keys(wanted: Sequence[tuple[str, str]]) -> list[str]:
    """Letters for commands, given as (the key the program chose or "", the text). No key is the beginning of another one. A
    text gives its first free letter; two characters are used once the single ones run out."""
    found = [key.upper() for key, _text in wanted]
    taken = {key[0] for key in found if key}
    open_ones = [index for index, key in enumerate(found) if not key]
    free = [char for char in KEYS if char not in taken]
    starts = 0  # how many of the free characters begin a pair
    while starts < len(free) and len(free) - starts + starts * len(KEYS) < len(open_ones):
        starts += 1
    pairs = [first + second for first in free[len(free) - starts:] for second in KEYS] if starts else []
    taken |= {pair[0] for pair in pairs}
    left = len(free) - starts  # of the single characters
    for index in open_ones:
        letter = next((char for char in wanted[index][1].upper() if len(char) == 1 and char.isalnum() and char not in taken), "") if left > 0 else ""
        if letter:
            taken.add(letter)
            left -= 1
            found[index] = letter
    for index in open_ones:  # those whose text has none left take what the others did not want
        if not found[index]:
            letter = next((char for char in KEYS if char not in taken), "")
            taken.add(letter)
            found[index] = letter or (pairs.pop(0) if pairs else "")
    return found


def _check_key(key: Any, others: Iterable[str]) -> str:
    """The letters a program chose, checked against those of the neighbours."""
    if not isinstance(key, str) or len(key) > 3 or (key and not key.isalnum()):
        raise ValueError(f"key must be one to three letters or digits, not {key!r}")
    key = key.upper()
    for other in others:
        if key and other and (key.startswith(other) or other.startswith(key)):
            raise ValueError(f"key {key!r} cannot be told from {other!r}, which is taken")
    return key


def _check_variable(variable: Any) -> tk.Variable | None:
    if variable is not None and not isinstance(variable, tk.Variable):
        raise ValueError(f"variable must be a tkinter variable, not {variable!r}")
    return variable


def _check_colour(widget: tk.Misc, colour: Any, name: str = "colour") -> str:
    """A colour of the palette by its name, or any colour of Tk; empty for none."""
    if not colour or colour in look.TOKENS:
        return colour or ""
    try:
        widget.winfo_rgb(colour)
    except tk.TclError:
        raise ValueError(f"{name} must be a name such as 'accent' or a colour such as '#2060c0', not {colour!r}") from None
    return str(colour)


@dataclass
class _Sizes:
    """The heights of the ribbon, in screen pixels."""

    line: int
    row: int
    caption: int
    group: int
    band: int
    strip: int
    quick: int

    @classmethod
    def of(cls, widget: tk.Misc) -> _Sizes:
        line = look.line_height(widget)
        row, caption = max(look.px(widget, 25), line + look.px(widget, 7)), line + look.px(widget, 2)
        group = look.px(widget, 4) + ROWS * row + caption + look.px(widget, 4)
        return cls(line, row, caption, group, group + 2 * look.px(widget, 3), max(look.px(widget, 32), line + look.px(widget, 14)),
                   row + 2 * look.px(widget, 3))


# -- the parts that are drawn -----------------------------------------------------------------------------------------------


class _Part(press.Pressable):
    """A drawn part of the ribbon. The ribbon says which of them Tab reaches and where the arrow keys lead. A click leaves the
    keyboard where it is, so that a command can work on what is chosen in the page."""

    def __init__(self, master: tk.Misc, bar: Ribbon, state: str = "normal", **options: Any) -> None:
        self.ribbon = bar
        super().__init__(master, state=state, **options)
        tk.Canvas.configure(self, takefocus=0)
        for name in ("space", "Return", "KP_Enter"):
            self.listen(f"<{name}>", lambda _event: self._key_press())
        for way in ("left", "right", "up", "down", "home", "end"):
            self.listen(f"<{way.capitalize()}>", lambda _event, way=way: self.arrow(way) or "break")
        self.listen("<Alt-Down>", lambda _event: self.open_down() or "break")
        self.listen("<Escape>", lambda _event: bar._back() or "break")
        self.listen("<<PrevWindow>>", lambda _event: bar._tab_back(self))
        self.listen("<FocusIn>", lambda _event: bar._stop_at(self))

    @property
    def enabled(self) -> bool:
        return self._state == "normal" and self.ribbon.enabled

    def _take_focus(self, _event: tk.Event) -> None:
        """See the class text."""

    def _apply_enabled(self) -> None:
        super()._apply_enabled()
        if self._ready:
            if not self.enabled:
                self.put_away()  # an open menu or list would still run its entries
            self.ribbon._rove()

    def arrow(self, way: str) -> None:
        self.ribbon._move(self, way)

    def open_down(self) -> None:
        """Open what hangs below the part, when something does."""

    def put_away(self) -> None:
        """The part is hidden: close what it opened."""

    def focus_line(self, box: Box, radius: float, palette: dict[str, str]) -> None:
        if self.ringed:
            self.round_rect(*box, radius, outline=look.style_colour(self, "focus", palette["accent"]), width=look.focus_width(self), tags="ring")


class _Still(ctl.Control):
    """A drawn part that does nothing. A click on it leaves the keyboard where it is."""

    focusable = False

    def _take_focus(self, _event: tk.Event) -> None:
        """See the class text."""


class _Menu(PopupMenu):
    """The menu of a command. Choosing an entry first closes what the ribbon has open over the page."""

    def __init__(self, owner: _Part, items: Any) -> None:
        self.home, self.source = owner, items
        super().__init__(owner, () if callable(items) else items)
        self.on_close = lambda: owner.invalidate() if look.alive(owner) else None

    def drop(self, first: bool = False, under: tk.Misc | None = None) -> None:
        """Open below ``under``, or close when it is open. ``first`` lights the first entry, for the keyboard."""
        if self.is_open:
            self.close()
            return
        if callable(self.source):
            self.items = self.source()
        self.owner = under or self.home
        self.open()
        if first:
            self.move(1)
        self.home.invalidate()

    def _choose(self, panel: Any, index: int) -> None:
        item = panel.items[index] if index >= 0 else None
        if item is not None and item.enabled and not item.items:
            self.close()
            self.home.ribbon._dismiss()
        super()._choose(panel, index)


def _check_items(items: Any) -> Any:
    if callable(items):
        return items
    if isinstance(items, str) or not isinstance(items, Iterable):
        raise ValueError(f"items must be a list of menu items or a function that returns one, not {items!r}")
    return [navigation.SEPARATOR if item is None else item for item in navigation.menu_items(items)]


class RibbonButton(_Part):
    """A command of a group or of the quick access: a ``button``, a ``toggle``, a ``menu`` or a ``split`` button (a command and a
    menu). ``text``, ``icon``, ``tooltip``, ``command``, ``large`` and ``state`` can be changed at any time. ``value`` tells
    whether it is down."""

    text = Option(words)
    icon = Option(icon_name)
    tooltip = Option(words)
    command = Option(handler)
    large = Option(flag)

    def __init__(self, master: tk.Misc, bar: Ribbon, kind: str = "button", text: str = "", command: Callable[..., Any] | None = None, icon: str = "",
                 large: bool = False, tooltip: str = "", items: Any = (), value: Any = False, variable: tk.Variable | None = None,
                 state: str = "normal", home: Any = None) -> None:
        self.kind, self.home, self.key = kind, home, ""
        self.text, self.icon, self.tooltip, self.command, self.large = text, icon, tooltip, command, large
        self.mode = "large" if large else "small"
        self.mnemonic = ""  # the letter an action marks with &
        self._own: tuple[str, str, str] | None = None  # what a linked action replaces
        self._keys, self._from_action, self._action_checks = "", "", False
        self._widths: dict[str, int] = {}
        self._down, self._variable = ctl.truthy(value), _check_variable(variable)
        checked = _check_items(items)
        super().__init__(master, bar, ctl.check_state(state))
        self.menu = _Menu(self, checked) if kind in ("menu", "split") else None
        Tooltip(self, self.hint)
        if variable is not None and kind == "toggle":
            self._down = self._read()
            look.trace(self, variable, lambda: self._set(self._read()))

    # -- value ------------------------------------------------------------------------------------------

    @property
    def value(self) -> Any:
        return self._down

    @value.setter
    def value(self, down: Any) -> None:
        if self.kind != "toggle":
            raise ValueError("value belongs to a command made with add_toggle")
        self._set(ctl.truthy(down))

    def _read(self) -> bool:
        try:
            return ctl.truthy(self._variable.get())  # type: ignore[union-attr]
        except tk.TclError:  # text in an IntVar
            return self._down

    def _set(self, down: bool) -> None:
        if down is self._down:
            return
        self._down = down
        if self._variable is not None:
            number = isinstance(self._variable, (tk.BooleanVar, tk.IntVar, tk.DoubleVar))
            self._variable.set(int(down) if number else str(int(down)))
        self.invalidate()
        self._changed()

    # -- running -----------------------------------------------------------------------------------------

    def invoke(self) -> Any:
        """Do what a click does. A disabled command does nothing."""
        if not self.enabled:
            return None
        if self.kind == "menu":
            return self.open_menu()
        self.put_away()
        self.ribbon._dismiss()
        if self.kind == "toggle" and not self._action_checks:
            self._set(not self._down)
        if self.command is None or not look.alive(self):
            return None
        return self.command(self._down) if self.kind == "toggle" else self.command()

    def press(self, part: str) -> None:
        self.open_menu() if part == "menu" else self.invoke()

    def open_menu(self, first: bool = False, under: tk.Misc | None = None) -> None:
        """Open the menu, or close it when it is open."""
        if self.menu is not None and self.enabled:
            self.menu.drop(first, under)

    def open_down(self) -> None:
        self.open_menu(first=True)

    def _key_press(self, part: str = "main") -> str:
        self._by_pointer = False
        if self.kind == "menu":
            self.open_down()
            return "break"
        return super()._key_press(part)

    def put_away(self) -> None:
        if self.menu is not None:
            self.menu.close()

    # -- what ``actions.Action.link_tool`` asks of a tool ---------------------------------------------------

    def set_command(self, command: Callable[[], Any]) -> None:
        self._own = (self.text, self.icon, self.tooltip)
        self.command = lambda *_down: command()

    def apply_action(self, action: actions.Action) -> None:
        """Show the action: its caption, icon, tooltip and state, or its own where the action has nothing to say."""
        text, icon, tip = self._own or (self.text, self.icon, self.tooltip)
        caption, letter = actions.split_caption(action.text) if action.text else ("", None)
        self.mnemonic = caption[letter] if letter is not None else ""
        self._keys = actions.describe_shortcut(action.shortcut)
        named = isinstance(action.image, str) and action.image in navigation.icons.ICONS
        for name, value in (("text", caption or text), ("icon", action.image if named else icon), ("tooltip", action.tooltip or tip)):
            if getattr(self, name) != value:
                setattr(self, name, value)
        self._action_checks = action.checkable
        if action.checkable:
            self._set(action.checked)
        if action.enabled != (self.state == "normal"):
            self.configure(state="normal" if action.enabled else "disabled")

    def alive(self) -> bool:
        return look.alive(self)

    # -- sizes ----------------------------------------------------------------------------------------------

    def hint(self) -> str:
        """The tooltip: the name when it does not show, the shortcut and the explanation."""
        lines = []
        if self.mode == "icon" or self._keys:
            lines.append(f"{self.text} ({self._keys})".strip() if self._keys else self.text)
        return "\n".join(line for line in (*lines, self.tooltip) if line)

    @property
    def arrowed(self) -> bool:
        return self.kind in ("menu", "split")

    def mode_at(self, level: int) -> str:
        """How the command is drawn in a group of this size."""
        return "large" if self.large and level == FULL else "icon" if level == ICONS and self.icon else "small"

    @staticmethod
    def rows_of(mode: str) -> int:
        return 1 if mode in ("small", "icon") else ROWS

    def set_mode(self, mode: str) -> None:
        if mode != self.mode:
            self.mode = mode
            self.invalidate()

    def lines(self) -> list[str]:
        """The text of a large command in one line or two."""
        font, most, text = self.font(), self.px(110), " ".join(self.text[:200].split())
        parts = text.split(" ")
        if len(parts) < 2 or font.measure(text) <= self.px(44):
            return [ctl.fit_text(font, text, most)] if text else []
        halves = [(" ".join(parts[:cut]), " ".join(parts[cut:])) for cut in range(1, len(parts))]
        best = min(halves, key=lambda pair: max(font.measure(pair[0]), font.measure(pair[1])))
        return [ctl.fit_text(font, half, most) for half in best]

    def wide(self, mode: str) -> int:
        """How wide the command wants to be in this mode."""
        if mode not in self._widths:
            self._widths[mode] = self._measure(mode)
        return self._widths[mode]

    def _measure(self, mode: str) -> int:
        font, side = self.font(), self.px(6)
        if mode == "large":
            lines = [font.measure(line) for line in self.lines()]
            if self.arrowed and len(lines) == 2:
                lines[1] += self.px(14)
            return max(self.px(44), max(lines, default=0) + 2 * side)
        arrow = self.px(16) if self.arrowed else 0
        glyph = self.px(16) if self.icon else 0
        if mode == "icon":
            return glyph + 2 * side + arrow
        text = min(font.measure(self.text[:400]), self.px(220))
        return 2 * side + glyph + (self.px(5) if glyph and text else 0) + text + arrow

    def natural(self, width: int) -> tuple[int, int]:
        return self.wide(self.mode), self.ribbon.sizes.row * self.rows_of(self.mode)

    def restyle(self) -> None:
        self._widths.clear()

    def _option_changed(self, name: str) -> None:
        self._widths.clear()
        super()._option_changed(name)
        if name in ("text", "icon", "large") and self.home is not None:
            self.home._content_changed()

    # -- drawing ----------------------------------------------------------------------------------------------

    def areas(self) -> dict[str, Box]:
        """The parts that can be pressed: a split button has two."""
        width, height = self.winfo_width(), self.winfo_height()
        if self.kind != "split":
            return {"main": (0, 0, width, height)}
        if self.mode == "large":
            cut = self._top(height) + self.px(22) + self.px(2)
            return {"main": (0, 0, width, cut), "menu": (0, cut, width, height)}
        cut = width - self.px(16)
        return {"main": (0, 0, cut, height), "menu": (cut, 0, width, height)}

    def part_at(self, x: int, y: int) -> str:
        return next((part for part, box in self.areas().items() if box[0] <= x < box[2] and box[1] <= y < box[3]), "")

    @property
    def opened(self) -> bool:
        return self.menu is not None and self.menu.is_open

    def focus_line(self, box: Box, radius: float, palette: dict[str, str]) -> None:
        super().focus_line(box, radius, palette)
        if self.ringed and self._down and look.solid(self) and not self.classic:  # the ring does not show on the accent colour
            left, top, right, bottom = box
            inset = look.focus_width(self)
            self.round_rect(left + inset, top + inset, right - inset, bottom - inset, max(1, radius - inset),
                            outline=look.chosen(self, palette)[1], width=self.px(1), tags="ring")

    def _draw_face(self, part: str, box: Box, corners: str, palette: dict[str, str]) -> None:
        held = self.held == part == self.hot or self.opened and part == ("menu" if self.kind == "split" else "main")
        latched = self._down and part == "main"
        if self.classic:
            press.classic_button(self, *box, palette, held=held, latched=latched, corners=corners)
            return
        fill = look.chosen(self, palette)[0] if latched and self.enabled else palette["accent_soft"] if latched else ""
        if self.enabled and (held or self.hot == part):
            fill = look.blend(self, fill or self.backdrop(), palette["text"], 0.14 if held else 0.07)
        if fill:
            self.round_rect(*box, self.px(6), fill=fill, corners=corners)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        areas = self.areas()
        sides = {"main": "all"} if len(areas) == 1 else {"main": "top", "menu": "bottom"} if self.mode == "large" else {"main": "left", "menu": "right"}
        for part, box in areas.items():
            self._draw_face(part, box, sides[part], palette)
        whole = (0, 0, width, height)
        if len(areas) == 2 and not self.classic and self.enabled and (self.hot or self.opened):  # the two belong together
            self.round_rect(*whole, self.px(6), outline=palette["border"], width=self.px(1))
        ink = self.ink(palette)
        if self._down and self.enabled and look.solid(self) and not self.classic:  # a toggle has one part: all of it is filled
            ink = look.chosen(self, palette)[1]
        self._draw_large(width, height, ink) if self.mode == "large" else self._draw_small(width, height, ink)
        self.focus_line(whole, self.px(6), palette)

    def _top(self, height: int) -> int:
        """Where the icon of a large command begins: with two lines of text below it, it stands in the middle."""
        return max(self.px(3), (height - self.px(22) - self.px(5) - 2 * self.ribbon.sizes.line) // 2)

    def _draw_large(self, width: int, height: int, ink: str) -> None:
        font, lines, tall = self.font(), self.lines(), self.ribbon.sizes.line
        glyph, top = self.px(22), self._top(height)
        count = max(len(lines), 2 if self.arrowed else 1)
        if self.icon:
            self.picture(self.icon, width / 2, top + glyph / 2, glyph, ink)
            top += glyph + self.px(5)
        else:
            top = (height - count * tall) // 2
        for number, line in enumerate(lines):
            arrow = self.px(14) if self.arrowed and number == 1 else 0
            self.create_text((width - arrow) / 2, top + number * tall, text=line, anchor="n", font=font, fill=ink)
        if self.arrowed:
            after = (width + font.measure(lines[1])) / 2 if len(lines) == 2 else width / 2
            self.chevron(after, top + 1.5 * tall, ink, "down", 3)

    def _draw_small(self, width: int, height: int, ink: str) -> None:
        left, glyph, right = self.px(6), self.px(16), width - (self.px(16) if self.arrowed else 0)
        if self.icon:
            across = right / 2 if self.mode == "icon" else left + glyph / 2
            self.picture(self.icon, across, height / 2, glyph, ink)
            left += glyph + self.px(5)
        if self.mode == "small" and self.text:
            shown = ctl.fit_text(self.font(), self.text[:400], right - left - self.px(3))
            self.create_text(left, height / 2, text=shown, anchor="w", font=self.font(), fill=ink)
        if self.arrowed:
            self.chevron(width - self.px(8), height / 2, ink, "down", 3)


# -- gallery ------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Choice:
    """One choice of a gallery: its value, and a text, an icon or a ``colour`` that stand for it."""

    value: Any
    text: str = ""
    icon: str = ""
    colour: str = ""


class _Cells:
    """How the cells of a gallery are drawn, in the row of the ribbon and in the list of all."""

    def __init__(self, gallery: RibbonGallery) -> None:
        self.gallery = gallery

    def draw(self, on: ctl.Control, index: int, box: Box, palette: dict[str, str], lit: bool, active: bool, focused: bool) -> None:
        choice, ink = self.gallery.choices[index], on.ink(palette)
        left, top, right, bottom = box
        if index == self.gallery.index and on.enabled:
            fill, ink = look.chosen(on, palette, focused)
            if on.classic:
                on.create_rectangle(*box, fill=fill, width=0, tags="chosen")
            else:
                on.round_rect(*box, on.px(6), fill=fill, tags="chosen")
        elif lit and not on.classic:
            on.round_rect(*box, on.px(6), fill=look.lit(on, palette))
        font, tall, middle = on.font(0.92), on.font(0.92).metrics("linespace"), (left + right) / 2
        text = ctl.fit_text(font, choice.text[:200], right - left - on.px(6))
        mark = on.px(20) if choice.icon or choice.colour else 0
        start = (top + bottom - mark - (on.px(3) if mark and text else 0) - (tall if text else 0)) / 2
        if choice.icon:
            on.stamp(navigation.icons.image(on, choice.icon, mark, ink), middle - mark / 2, start)
        elif choice.colour:
            colour = palette.get(choice.colour, choice.colour)
            on.create_rectangle(middle - on.px(13), start, middle + on.px(13), start + mark, fill=colour, outline=palette["border"])
        if text:
            on.create_text(middle, start + mark + (on.px(3) if mark else 0), text=text, anchor="n", font=font, fill=ink)
        if active:
            on.round_rect(*box, on.px(6), outline=look.style_colour(on, "focus", palette["accent"]), width=on.px(1), tags="ring")


class _Drop(fieldbox.Drop):
    """The list of all choices. It remembers whether it had the keyboard, to give it back."""

    had_keyboard = False

    def close(self) -> None:
        if not self._closed:
            self.had_keyboard = _inside(str(self.tk.call("focus")), self)
        super().close()


class _Grid(press.Pressable):
    """The cells in the list of all: only the rows that show are drawn."""

    def __init__(self, master: tk.Misc, gallery: RibbonGallery) -> None:
        self.gallery, self.top_row = gallery, 0
        self.active = max(0, gallery.index)
        super().__init__(master)
        for sequence in navigation.WHEEL:
            self.listen(sequence, lambda event: self._scroll(self.top_row + navigation._wheel_step(event)))
        for name, step in (("Left", -1), ("Right", 1), ("Up", -gallery.columns), ("Down", gallery.columns), ("Home", -10**9), ("End", 10**9),
                           ("Prior", -DROP_ROWS * gallery.columns), ("Next", DROP_ROWS * gallery.columns)):
            self.listen(f"<{name}>", lambda _event, step=step: self._step(step))
        for name in ("space", "Return", "KP_Enter"):
            self.listen(f"<{name}>", lambda _event: gallery.choose(self.active) or "break")
        for name in ("<Tab>", "<Alt-Up>"):
            self.listen(name, lambda _event: gallery.close() or "break")
        self.listen("<FocusOut>", lambda _event: look.later(self, self._look_at_focus))
        self.see(self.active)

    @property
    def rows(self) -> int:
        return -(-len(self.gallery.choices) // self.gallery.columns)

    def natural(self, width: int) -> tuple[int, int]:
        wide, high = self.gallery.cell
        return self.gallery.columns * wide, min(DROP_ROWS, self.rows) * high

    def _look_at_focus(self) -> None:
        if not _inside(str(self.tk.call("focus")), self.winfo_toplevel()):
            self.gallery.close()

    def _scroll(self, row: int) -> None:
        row = max(0, min(row, self.rows - DROP_ROWS))
        if row != self.top_row:
            self.top_row = row
            self.invalidate()

    def see(self, index: int) -> None:
        row = index // self.gallery.columns
        self._scroll(min(row, max(self.top_row, row - DROP_ROWS + 1)))

    def _step(self, step: int) -> str:
        last, wanted = len(self.gallery.choices) - 1, self.active + step
        if abs(step) == self.gallery.columns and not 0 <= wanted <= last:
            wanted = self.active  # no cell above or below
        self.active = max(0, min(wanted, last))
        self.see(self.active)
        self.invalidate()
        return "break"

    def box_of(self, index: int) -> Box:
        wide, high = self.gallery.cell
        left, top = index % self.gallery.columns * wide, (index // self.gallery.columns - self.top_row) * high
        return left, top, left + wide, top + high

    def part_at(self, x: int, y: int) -> str:
        wide, high = self.gallery.cell
        index = (y // high + self.top_row) * self.gallery.columns + x // wide
        return f"cell:{index}" if x >= 0 <= y and x // wide < self.gallery.columns and index < len(self.gallery.choices) else ""

    def press(self, part: str) -> None:
        self.gallery.choose(int(part[5:]))

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        columns = self.gallery.columns
        for index in range(self.top_row * columns, min(len(self.gallery.choices), (self.top_row + DROP_ROWS) * columns)):
            self.gallery.cells.draw(self, index, self.box_of(index), palette, self.hot == f"cell:{index}", index == self.active, True)


class RibbonGallery(RibbonButton):
    """Choices shown side by side, with arrows to the others and a list of all. ``value`` is the value of the chosen one or None.
    ``command(value)`` runs when the user chooses, also the same one again; ``on_change`` when the value changes."""

    def __init__(self, master: tk.Misc, bar: Ribbon, text: str, choices: Iterable[Any], command: Callable[[Any], Any] | None = None, value: Any = None,
                 variable: tk.Variable | None = None, columns: int = 4, icon: str = "", tooltip: str = "", state: str = "normal", home: Any = None) -> None:
        self.columns = ctl.whole(columns, "columns", 1, MAX_COLUMNS)
        self._choices, self._places = self._checked(master, choices)
        self.index = self._place(value)
        self.cells, self._cell = _Cells(self), (0, 0)
        self._popup: _Drop | None = None
        self.drop: _Grid | None = None
        self._before = ""
        self.row, self.active = 0, max(0, self.index)
        super().__init__(master, bar, "menu", text, command, icon, True, tooltip, state=state, variable=variable, home=home)
        self.mode = "full"
        self.menu = None
        for sequence in navigation.WHEEL:
            self.listen(sequence, lambda event: self._scroll(self.row + navigation._wheel_step(event)))
        if variable is not None:
            held = self._held_index()
            if held is not None and held >= 0:
                self.index = held
            else:
                self._write()
            look.trace(self, variable, self._from_variable)
        self._see(self.index)

    # -- the choices and the value ------------------------------------------------------------------------------

    @staticmethod
    def _checked(widget: tk.Misc, choices: Any) -> tuple[list[Choice], dict[str, int]]:
        if isinstance(choices, str) or not isinstance(choices, Iterable):
            raise ValueError(f"choices must be a list of Choice, (value, text) or text, not {choices!r}")
        found, places = [], {}
        for raw in choices:
            choice = raw if isinstance(raw, Choice) else Choice(*raw) if isinstance(raw, tuple) and 1 <= len(raw) <= 4 else Choice(raw, str(raw))
            icon_name(choice.icon, "icon")
            _check_colour(widget, choice.colour)
            if str(choice.value) in places:
                raise ValueError(f"choices must have different values, and {choice.value!r} is there twice")
            places[str(choice.value)] = len(found)
            found.append(choice if choice.text or choice.icon or choice.colour else Choice(choice.value, str(choice.value)))
        return found, places

    def _place(self, value: Any) -> int:
        if value is None:
            return -1
        if str(value) not in self._places:
            raise ValueError(f"value must be the value of a choice or None, not {value!r}")
        return self._places[str(value)]

    @property
    def choices(self) -> list[Choice]:
        return self._choices

    @choices.setter
    def choices(self, choices: Iterable[Any]) -> None:
        found, places = self._checked(self, choices)
        self.close()
        value = self.value
        self._choices, self._places = found, places
        self.index = places.get(str(value), -1) if value is not None else -1
        self._cell, self.row = (0, 0), 0
        self._widths.clear()
        self._see(self.index)
        self.invalidate()
        if self.home is not None:
            self.home._content_changed()
        if value is not None and self.index < 0:
            if self._variable is not None:
                try:
                    stale = str(self._variable.get()) == str(value)
                except tk.TclError:  # text in an IntVar
                    stale = False
                if stale:  # what the program has put there since stays
                    self._write()
            self._changed()

    @property
    def value(self) -> Any:
        return self._choices[self.index].value if self.index >= 0 else None

    @value.setter
    def value(self, value: Any) -> None:
        self._put(self._place(value))

    def _put(self, index: int) -> None:
        if index == self.index:
            return
        self.index = index
        self._see(index)
        self._write()
        self.invalidate()
        self._changed()

    def _write(self) -> None:
        if self._variable is not None and (self.index >= 0 or isinstance(self._variable, tk.StringVar)):
            text = str(self.value) if self.index >= 0 else ""
            try:
                held = str(self._variable.get())
            except tk.TclError:
                held = ""
            if held != text:
                self._variable.set(self.value if self.index >= 0 else "")

    def _held_index(self) -> int | None:
        """The place of the choice the variable names: -1 when it is empty, None when it holds something else."""
        try:
            held = str(self._variable.get())  # type: ignore[union-attr]
        except tk.TclError:  # text in an IntVar
            return None
        return self._places.get(held, -1 if held == "" else None)

    def _from_variable(self) -> None:
        """A value that is no choice changes nothing; an empty one chooses nothing."""
        held = self._held_index()
        if held is not None:
            self._put(held)

    def choose(self, index: int) -> None:
        """What a click on a choice does."""
        if self.enabled and 0 <= index < len(self._choices):
            self.active = index
            value = self._choices[index].value
            self.close()
            self.ribbon._dismiss()
            self._put(index)
            if self.command is not None and look.alive(self):
                self.command(value)

    # -- sizes ----------------------------------------------------------------------------------------------------

    def mode_at(self, level: int) -> str:
        return ("full", "half", "large")[level]

    @property
    def cell(self) -> tuple[int, int]:
        """The size of a cell."""
        if not self._cell[0]:
            font = self.font(0.92)
            text = max((font.measure(choice.text[:40]) for choice in self._choices[:MEASURED]), default=0)
            self._cell = max(self.px(48), min(text + self.px(14), self.px(110))), self.ribbon.sizes.row * ROWS - 2 * self.px(3)
        return self._cell

    def shown_columns(self, mode: str = "") -> int:
        return max(1, (self.columns + 1) // 2) if (mode or self.mode) == "half" else self.columns

    def _measure(self, mode: str) -> int:
        return super()._measure(mode) if mode == "large" else self.shown_columns(mode) * self.cell[0] + self.px(18) + 2 * self.px(3)

    def restyle(self) -> None:
        super().restyle()
        self._cell = (0, 0)

    def set_mode(self, mode: str) -> None:
        super().set_mode(mode)
        self._see(self.index)

    # -- the row in the ribbon ---------------------------------------------------------------------------------------

    @property
    def last_row(self) -> int:
        return max(0, -(-len(self._choices) // self.shown_columns()) - 1)

    def _scroll(self, row: int) -> None:
        row = max(0, min(row, self.last_row))
        if row != self.row:
            self.row = row
            self.invalidate()

    def _see(self, index: int) -> None:
        if index >= 0:
            self.active = index
        self.active = max(0, min(self.active, len(self._choices) - 1))
        self._scroll(self.active // self.shown_columns())

    def areas(self) -> dict[str, Box]:
        if self.mode == "large":
            return super().areas()
        width, height, edge = self.winfo_width(), self.winfo_height(), self.px(3)
        wide, columns = self.cell[0], self.shown_columns()
        first = self.row * columns
        found = {f"cell:{index}": (edge + (index - first) * wide, edge, edge + (index - first + 1) * wide, height - edge)
                 for index in range(first, min(first + columns, len(self._choices)))}
        left = width - self.px(18)
        for number, name in enumerate(("up", "down", "all")):
            found[name] = (left, number * height // 3, width, (number + 1) * height // 3)
        return found

    def box_of(self, part: str) -> Box:
        return self.areas()[part]

    def part_at(self, x: int, y: int) -> str:
        part = super().part_at(x, y)
        return "" if part == "up" and self.row == 0 or part == "down" and self.row >= self.last_row else part

    def invoke(self) -> None:
        self.open()

    def press(self, part: str) -> None:
        if self.is_open:
            self.close()
        elif part.startswith("cell:"):
            self.choose(int(part[5:]))
        elif part in ("up", "down"):
            self._scroll(self.row + (1 if part == "down" else -1))
        else:
            self.open()

    def _key_press(self, part: str = "main") -> str:
        self._by_pointer = False
        if self.mode == "large":
            self.open()
        else:
            self.choose(self.active)
        return "break"

    def arrow(self, way: str) -> None:
        step = {"left": -1, "right": 1}.get(way, 0)
        if step and self.mode != "large" and self.enabled and 0 <= self.active + step < len(self._choices):
            self._by_pointer = False
            self.active += step
            self._scroll(self.active // self.shown_columns())
            self.invalidate()
        else:
            super().arrow(way)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        if self.mode == "large":
            super().draw(width, height, palette)
            return
        areas, side = self.areas(), self.px(18)
        fill = palette["surface"] if self.enabled else palette["surface_alt"]
        if self.classic:
            self.round_rect(0, 0, width - side, height, self.px(6), fill=fill, relief="sunken")
        else:
            self.round_rect(0, 0, width, height, self.px(6), fill=fill, outline=palette["border"], width=self.px(1))
            self.create_line(width - side, self.px(1), width - side, height - self.px(1), fill=palette["border"])
        for part, box in areas.items():
            if part.startswith("cell:"):
                index = int(part[5:])
                self.cells.draw(self, index, box, palette, self.hot == part, self.ringed and index == self.active, self._focused)
                continue
            able = self.enabled and (part == "all" and bool(self._choices) or part == "up" and self.row > 0 or part == "down" and self.row < self.last_row)
            if self.classic:
                press.classic_button(self, *box, palette, held=self.held == part == self.hot or part == "all" and self.is_open, corners="none")
            elif able and self.hot == part:
                self.round_rect(box[0] + self.px(2), box[1] + self.px(2), box[2] - self.px(2), box[3] - self.px(2), self.px(4),
                                fill=look.blend(self, fill, palette["text"], 0.14 if self.held else 0.07))
            ink, middle = palette["text" if able else "text_disabled"], (box[1] + box[3]) / 2
            across = (box[0] + box[2]) / 2
            if part == "all":  # a line over the arrow: there is more than a row
                self.create_line(across - self.px(4), middle - self.px(3), across + self.px(4), middle - self.px(3), fill=ink)
            self.chevron(across, middle + (self.px(2) if part == "all" else 0), ink, "up" if part == "up" else "down", 3)
        if not self._choices:
            self.focus_line((0, 0, width, height), self.px(6), palette)

    # -- the list of all ------------------------------------------------------------------------------------------------

    @property
    def is_open(self) -> bool:
        return self._popup is not None and self._popup.is_open

    opened = is_open

    def open_menu(self, first: bool = False, under: tk.Misc | None = None) -> None:
        self.open()

    def open(self) -> None:
        """Show all choices in a list below. Without choices there is none."""
        if self.is_open or not self.enabled or not self._choices or not self.winfo_viewable():
            return
        self._before = str(self.tk.call("focus"))
        popup = self._popup = _Drop(self, self._drop_closed)
        self.drop = grid = _Grid(popup.body, self)
        grid.pack(fill="both", expand=True)
        popup.show(width=grid.winfo_reqwidth())
        if popup.is_open:
            grid.focus_force()
            self.invalidate()

    def close(self) -> None:
        """Close the list of all."""
        if self._popup is not None:
            self._popup.close()

    put_away = close

    def _drop_closed(self) -> None:
        popup, self._popup, self.drop = self._popup, None, None
        if popup is not None and popup.had_keyboard:
            self.ribbon._focus_path(self._before, force=True)
        if look.alive(self):
            self.invalidate()


# -- where commands stand ------------------------------------------------------------------------------------------------


@dataclass
class _Item:
    """A command or a widget in a group."""

    widget: Any
    key: str = ""
    rows: int = 0  # of a widget; 0: as many as it needs


class _Commands:
    """The methods that add commands, for a group and for the quick access."""

    ribbon: Ribbon
    _items: list[_Item]

    @property
    def commands(self) -> list[Any]:
        """The commands and widgets, in order."""
        return [item.widget for item in self._items]

    @property
    def parts(self) -> list[RibbonButton]:
        """The commands without the widgets of the program."""
        return [item.widget for item in self._items if isinstance(item.widget, RibbonButton)]

    def _neighbour_keys(self) -> list[str]:
        raise NotImplementedError

    def _content_changed(self) -> None:
        raise NotImplementedError

    def _check(self, text: Any, icon: str, action: Any, key: str) -> str:
        if action is not None and not isinstance(action, actions.Action):
            raise ValueError(f"action must be an actions.Action, not {action!r}")
        if not str(text or "").strip() and not icon and (action is None or not action.text):
            raise ValueError("a command needs a text or an icon")
        return _check_key(key, self._neighbour_keys())

    def _add(self, item: _Item, action: actions.Action | None = None) -> Any:
        widget = item.widget
        self._items.append(item)
        widget.bind("<Destroy>", lambda event: self._lost(item) if event.widget is widget else None, add="+")
        if action is not None:
            action.link_tool(widget)
        self._content_changed()
        return widget

    def _lost(self, item: _Item) -> None:
        if item in self._items:
            self._items.remove(item)
            self._content_changed()

    def _button(self, kind: str, text: str, command: Any, icon: str, large: bool, tooltip: str, key: str, action: Any, state: str,
                **options: Any) -> RibbonButton:
        key = self._check(text, icon, action, key)
        made = RibbonButton(self, self.ribbon, kind, text, command, icon, large, tooltip, state=state, home=self, **options)  # type: ignore[arg-type]
        made.key = key
        return self._add(_Item(made, key), action)

    def add_button(self, text: str = "", command: Callable[[], Any] | None = None, icon: str = "", large: bool = False, tooltip: str = "",
                   key: str = "", action: actions.Action | None = None, state: str = "normal") -> RibbonButton:
        """A command. An ``action`` gives it what it runs, its text and its state."""
        return self._button("button", text, command, icon, large, tooltip, key, action, state)

    def add_toggle(self, text: str = "", command: Callable[[bool], Any] | None = None, icon: str = "", large: bool = False, value: Any = False,
                   variable: tk.Variable | None = None, tooltip: str = "", key: str = "", action: actions.Action | None = None,
                   state: str = "normal") -> RibbonButton:
        """A command that stays down until it is pressed again; ``command`` gets the new state."""
        return self._button("toggle", text, command, icon, large, tooltip, key, action, state, value=value, variable=variable)

    def add_menu(self, text: str = "", items: Any = (), icon: str = "", large: bool = False, tooltip: str = "", key: str = "",
                 state: str = "normal") -> RibbonButton:
        """A button that opens a menu. ``items`` is what ``navigation.PopupMenu`` takes, or a function that returns it each time."""
        return self._button("menu", text, None, icon, large, tooltip, key, None, state, items=items)

    def add_split(self, text: str = "", command: Callable[[], Any] | None = None, items: Any = (), icon: str = "", large: bool = False, tooltip: str = "",
                  key: str = "", action: actions.Action | None = None, state: str = "normal") -> RibbonButton:
        """A command with a menu of related ones at its arrow."""
        return self._button("split", text, command, icon, large, tooltip, key, action, state, items=items)


class _Face(_Still):
    """What lies behind the commands of a group: its name, and the line that ends it or the raised panel of a classic style."""

    def __init__(self, group: RibbonGroup) -> None:
        self.group = group
        super().__init__(group)
        self.place(x=0, y=0, relwidth=1, relheight=1)
        tk.Misc.lower(self)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        if not self.group.is_open:
            if self.classic:
                self.round_rect(0, 0, width, height, self.px(8), fill=palette["window"], relief="raised")
            else:
                self.create_line(width - 1, self.px(4), width - 1, height - self.px(4), fill=palette["border"])
        font = self.font(0.92)
        self.create_text(width / 2, height - self.px(3), text=ctl.fit_text(font, self.group.text[:200], width - self.px(8)), anchor="s", font=font,
                         fill=palette["text" if self.classic else "text_muted"] if self.group.ribbon.enabled else palette["text_disabled"])


class _GroupButton(RibbonButton):
    """Stands for a group that has no room, and opens it in a panel."""

    def __init__(self, group: RibbonGroup) -> None:
        self.group = group
        super().__init__(group.ribbon.band, group.ribbon, "menu", group.text or "Group", None, group.icon, True)

    @property
    def opened(self) -> bool:
        return self.group.is_open

    def open_menu(self, first: bool = False, under: tk.Misc | None = None) -> None:
        if self.enabled:
            self.group.ribbon._toggle_panel(self.group, keyboard=first)


class RibbonGroup(_Commands, tk.Frame):
    """A named group of commands of a tab. It is the master of the widgets given to ``add_widget``. ``level`` tells its size now:
    ``FULL``, ``SMALL``, ``ICONS``, ``BUTTON`` or ``HIDDEN``. ``destroy()`` removes it."""

    def __init__(self, tab: RibbonTab, text: str, icon: str = "", key: str = "") -> None:
        self.tab, self.ribbon, self.key = tab, tab.ribbon, key
        self._text, self._icon = str(text), icon
        self._items: list[_Item] = []
        self._plans: dict[int, tuple[int, list[tuple[_Item, int, int, int, int, str]]]] = {}
        self.level = FULL
        self.shown = False
        super().__init__(self.ribbon.top, borderwidth=0, highlightthickness=0)
        self.face = _Face(self)
        self.button = _GroupButton(self)
        self._ground_keeper = overlay.Ground(self, chosen=True)
        self.bind("<Destroy>", self._gone, add="+")
        self.restyle()

    @property
    def text(self) -> str:
        return self._text

    @text.setter
    def text(self, text: str) -> None:
        self._text = str(text)
        self.button.text = self._text or "Group"
        self.face.invalidate()
        self._content_changed()

    @property
    def icon(self) -> str:
        """The icon of the button that stands for the group: its own, or that of its first command."""
        return self._icon or next((part.icon for part in self.parts if part.icon), "")

    @property
    def is_open(self) -> bool:
        """Whether the group is open in a panel."""
        return self.ribbon.panel.group is self

    def add_gallery(self, text: str, choices: Iterable[Any], command: Callable[[Any], Any] | None = None, value: Any = None,
                    variable: tk.Variable | None = None, columns: int = 4, icon: str = "", tooltip: str = "", key: str = "",
                    state: str = "normal") -> RibbonGallery:
        """Choices side by side, ``columns`` at a time: ``Choice``, (value, text, icon, colour) or a text. ``command`` gets the value."""
        key = self._check(text, icon, None, key)
        made = RibbonGallery(self, self.ribbon, text, choices, command, value, _check_variable(variable), columns, icon, tooltip, state, self)
        made.key = key
        return self._add(_Item(made, key))

    def add_widget(self, widget: tk.Widget, rows: int = 0, key: str = "") -> Any:
        """A widget of your own, made with the group as its master. It takes ``rows`` of the three rows, or as many as it needs."""
        if not isinstance(widget, tk.Misc) or widget.master is not self:
            raise ValueError("widget must be created with the group as its master")
        rows = ctl.whole(rows, "rows", 0, ROWS)
        key = _check_key(key, self._neighbour_keys())
        if widget in self.commands:
            raise ValueError("widget is in the group already")
        widget.bind("<Configure>", lambda _event: self._widget_resized(), add="+")
        self._ground_keeper.add(widget)
        return self._add(_Item(widget, key, rows))

    def _neighbour_keys(self) -> list[str]:
        return self.tab._keys()

    def _widget_resized(self) -> None:
        """A widget of the program asks for another size: the plans were made for the old one."""
        def wants() -> list[tuple[int, int]]:
            return [(item.widget.winfo_reqwidth(), item.widget.winfo_reqheight()) for item in self._items if not isinstance(item.widget, RibbonButton)]

        if self._plans and wants() != self._planned_for:
            self._content_changed()

    def _content_changed(self) -> None:
        self._plans.clear()
        if look.alive(self) and look.alive(self.button) and self.button.icon != self.icon:
            self.button.icon = self.icon
        self.ribbon._arrange_later()

    def restyle(self) -> None:
        self._plans.clear()
        for part in (*self.parts, self.button):
            part.restyle()
        tk.Frame.configure(self, background=self.ribbon.ground)
        self._ground_keeper.paint()

    # -- sizes ----------------------------------------------------------------------------------------------

    def widths(self) -> tuple[int, int, int, int]:
        return self.plan(FULL)[0], self.plan(SMALL)[0], self.plan(ICONS)[0], self.button.wide("large")

    def _rows_of(self, item: _Item) -> int:
        row = self.ribbon.sizes.row
        return item.rows or max(1, min(ROWS, -(-(item.widget.winfo_reqheight() - look.px(self, 4)) // row)))

    def plan(self, level: int) -> tuple[int, list[tuple[_Item, int, int, int, int, str]]]:
        """The width of the group at this size, and for each command its place, its size and how it is drawn."""
        if level in self._plans:
            return self._plans[level]
        self._planned_for = [(item.widget.winfo_reqwidth(), item.widget.winfo_reqheight()) for item in self._items
                             if not isinstance(item.widget, RibbonButton)]
        row, side, gap, top = self.ribbon.sizes.row, look.px(self, 6), look.px(self, 2), look.px(self, 4)
        columns: list[list[tuple[_Item, int, int, int, str]]] = []  # item, first row, rows, width, mode
        used = ROWS
        for item in self._items:
            part = item.widget if isinstance(item.widget, RibbonButton) else None
            mode = part.mode_at(level) if part else ""
            rows = part.rows_of(mode) if part else self._rows_of(item)
            if used + rows > ROWS:
                columns.append([])
                used = 0
            columns[-1].append((item, used, rows, part.wide(mode) if part else item.widget.winfo_reqwidth(), mode))
            used += rows
        x, placed = side, []
        for column in columns:
            wide = max(width for _item, _first, _rows, width, _mode in column)
            placed += [(item, x, top + first * row, wide, rows * row, mode) for item, first, rows, _width, mode in column]
            x += wide + gap
        caption = min(self.face.font(0.92).measure(self._text[:200]), look.px(self, 160)) + 2 * side
        width = max(x - (gap if columns else 0) + side, caption)
        shift = (width - (x - (gap if columns else 0) + side)) // 2
        self._plans[level] = width, [(item, left + shift, *rest) for item, left, *rest in placed]
        return self._plans[level]

    def arrange(self, level: int) -> None:
        """Put the commands in their places for this size."""
        for item, x, y, wide, high, mode in self.plan(level)[1]:
            if isinstance(item.widget, RibbonButton):
                item.widget.set_mode(mode)
                item.widget.place(x=x, y=y, width=wide, height=high - look.px(self, 1))
            else:  # without a width: it then follows what the widget asks for
                tall = item.widget.winfo_reqheight()
                item.widget.place(x=x, y=y + high // 2, anchor="w", height=high if tall > high else "")

    def show_in(self, master: tk.Misc, x: int, y: int, level: int) -> None:
        self.arrange(level)
        self.place(in_=master, x=x, y=y, width=self.plan(level)[0], height=self.ribbon.sizes.group)
        tk.Misc.lift(self, master)
        self.shown = True

    def hide(self) -> None:
        if self.shown:
            self.shown = False
            if self.ribbon._keyboard_in(self):
                self.ribbon.strip.focus_set()  # a hidden widget would go on taking the keys
            self.place_forget()
            for part in self.parts:
                part.put_away()

    def _gone(self, event: tk.Event) -> None:
        if event.widget is self:
            self.tab._lost(self)
            if look.alive(self.button):
                self.button.destroy()


class QuickAccess(_Commands, tk.Frame):
    """The row of small commands above the tabs, shown as icons. It is there while it has a command. ``hidden`` are the commands that
    do not fit; they are in a menu at the end."""

    def __init__(self, bar: Ribbon) -> None:
        self.ribbon = bar
        self._items: list[_Item] = []
        self.hidden: list[RibbonButton] = []
        super().__init__(bar, borderwidth=0, highlightthickness=0)
        self.more = RibbonButton(self, bar, "menu", "More", None, "more", items=self._rest)
        self.more.set_mode("icon")

    def _neighbour_keys(self) -> list[str]:
        return self.ribbon._top_keys()

    def _content_changed(self) -> None:
        self.ribbon._arrange_later()

    def _rest(self) -> list[MenuItem]:
        """The commands that do not fit, as entries of a menu."""
        found = []
        for part in self.hidden:
            name = part.text or part.icon.replace("_", " ").capitalize()

            def under(part: RibbonButton = part) -> None:
                part.open_menu(first=True, under=self.more)

            if part.kind != "menu":
                found.append(MenuItem(name, part.invoke, part.icon, checked=part.value if part.kind == "toggle" else None, enabled=part.enabled))
            if part.arrowed:
                found.append(MenuItem(f"{name}..." if part.kind == "split" else name, under, part.icon, enabled=part.enabled))
        return found

    def arrange(self, room: int) -> None:
        high, gap, side = self.ribbon.sizes.row, look.px(self, 2), look.px(self, 6)
        widths = [part.wide(part.mode_at(ICONS)) + gap for part in self.parts]
        count, left = len(widths), room - 2 * side
        if sum(widths) > left:
            left -= self.more.wide("icon")
            count = 0
            while count < len(widths) and widths[count] <= left:
                left -= widths[count]
                count += 1
        x, self.hidden = side, self.parts[count:]
        for number, part in enumerate(self.parts):
            if number < count:
                part.set_mode(part.mode_at(ICONS))
                part.place(x=x, rely=0.5, anchor="w", width=widths[number] - gap, height=high)
                x += widths[number]
            else:
                part.place_forget()
        if self.hidden:
            self.more.place(x=x, rely=0.5, anchor="w", width=self.more.wide("icon"), height=high)
        else:
            self.more.put_away()
            self.more.place_forget()


# -- tabs ---------------------------------------------------------------------------------------------------------------------


class RibbonTab:
    """A tab of a ribbon. One with a ``colour`` is contextual: it belongs to what is chosen in the page, and the program shows and
    hides it. ``text``, ``colour`` and ``visible`` can be changed."""

    def __init__(self, bar: Ribbon, text: str, name: str, key: str, colour: str, visible: bool) -> None:
        self.ribbon, self.name, self.key = bar, name, key
        self._text, self._colour, self._visible = text, colour, visible
        self.groups: list[RibbonGroup] = []

    @property
    def text(self) -> str:
        return self._text

    @text.setter
    def text(self, text: str) -> None:
        if not str(text).strip():
            raise ValueError(f"text must name the tab, not {text!r}")
        self._text = str(text)
        self.ribbon.strip.invalidate()

    @property
    def colour(self) -> str:
        return self._colour

    @colour.setter
    def colour(self, colour: str) -> None:
        self._colour = _check_colour(self.ribbon, colour)
        self.ribbon.strip.invalidate()

    @property
    def visible(self) -> bool:
        return self._visible

    @visible.setter
    def visible(self, visible: Any) -> None:
        if bool(visible) != self._visible:
            self._visible = bool(visible)
            self.ribbon._tabs_changed()

    def show(self, select: bool = False) -> None:
        """Make the tab visible, and with ``select`` the current one."""
        self.visible = True
        if select:
            self.ribbon._select(self)

    def hide(self) -> None:
        """Hide the tab. When it is the current one, the last ordinary tab becomes current again."""
        self.visible = False

    def add_group(self, text: str, icon: str = "", key: str = "") -> RibbonGroup:
        """Append a group. ``icon`` is for the button that stands for it when there is no room; without one it has the icon of its first command."""
        if self not in self.ribbon._tabs:
            raise ValueError("the tab was removed from its ribbon")
        group = RibbonGroup(self, text, icon_name(icon, "icon"), _check_key(key, self._keys()))
        self.groups.append(group)
        self.ribbon._arrange_later()
        return group

    def _keys(self) -> list[str]:
        return [key for group in self.groups for key in (group.key, *(item.key for item in group._items)) if key]

    def _lost(self, group: RibbonGroup) -> None:
        if group in self.groups:
            self.groups.remove(group)
            if self.ribbon.panel.group is group:
                self.ribbon._close_panel()
            self.ribbon._arrange_later()


class _Strip(_Part):
    """The row of tabs, with the arrow that folds the ribbon."""

    def __init__(self, bar: Ribbon) -> None:
        super().__init__(bar, bar)
        self.menu = _Menu(self, self._rest)
        self._tip_part = ""
        self._tip = Tooltip(self, self._hint, area=self._hint_area)
        self.listen("<Double-ButtonPress-1>", self._pressed_twice)
        self.listen("<Triple-ButtonPress-1>", self._pointer_pressed)
        self.listen("<KeyPress>", self._letter)
        self.listen("<<NextWindow>>", lambda _event: bar._tab_on())
        self.listen("<FocusOut>", lambda _event: bar._end_tips(give_back=False))

    # -- where things are -------------------------------------------------------------------------------------

    def natural(self, width: int) -> tuple[int, int]:
        return self.px(200), self.ribbon.sizes.strip

    def spots(self) -> dict[str, Box]:
        """The places of what fits: ``tab:3`` for the fourth tab, ``more`` for the menu of the others and ``fold`` for the arrow."""
        tabs = [(number, tab) for number, tab in enumerate(self.ribbon._tabs) if tab.visible]
        font, side, gap, small = self.font(), self.px(6), self.px(2), self.px(28)
        width, height = self.winfo_width(), self.ribbon.sizes.strip
        room = max(1, width - 2 * side - small)
        found: dict[str, Box] = {}
        wide = {number: min(font.measure(tab.text[:200]) + 2 * self.px(13), room - small - gap) for number, tab in tabs}
        shown = [number for number, _tab in tabs]
        if sum(wide.values()) + gap * len(wide) > room:
            current = next((number for number, tab in tabs if tab is self.ribbon.current), shown[0])
            left, shown = room - small - gap - wide[current] - gap, []
            for number, _tab in tabs:
                if number == current:
                    shown.append(number)
                elif wide[number] + gap <= left:
                    left -= wide[number] + gap
                    shown.append(number)
                else:
                    left = -1  # those after it stay out as well, so that the order is kept
        x = side
        for number in shown:
            found[f"tab:{number}"] = (x, 0, x + max(wide[number], self.px(12)), height)
            x += max(wide[number], self.px(12)) + gap
        if len(shown) < len(tabs):
            found["more"] = (x, 0, x + small, height)
        found["fold"] = (width - side - small, 0, width - side, height)
        return found

    def box_of(self, what: Any) -> Box | None:
        """The place of a tab, of ``more`` or of ``fold``, or None when it is not there."""
        if isinstance(what, RibbonTab):
            what = f"tab:{self.ribbon._tabs.index(what)}" if what in self.ribbon._tabs else ""
        return self.spots().get(what)

    def part_at(self, x: int, y: int) -> str:
        return next((part for part, box in self.spots().items() if box[0] <= x < box[2] and box[1] <= y < box[3]), "")

    def _tab(self, part: str) -> RibbonTab | None:
        number = int(part[4:]) if part.startswith("tab:") else -1
        return self.ribbon._tabs[number] if 0 <= number < len(self.ribbon._tabs) else None

    def _rest(self) -> list[MenuItem]:
        shown = self.spots()
        return [MenuItem(tab.text, lambda tab=tab: self.ribbon._tab_pressed(tab)) for number, tab in enumerate(self.ribbon._tabs)
                if tab.visible and f"tab:{number}" not in shown]

    # -- the tooltip --------------------------------------------------------------------------------------------

    def _hint(self) -> str:
        fold = "Show the commands (Ctrl+F1)" if self.ribbon.folded else "Fold the commands (Ctrl+F1)"
        return {"fold": fold, "more": "More tabs"}.get(self.hot, "")

    def _hint_area(self) -> Box:
        left, top, right, bottom = self.spots().get(self.hot, (0, 0, self.winfo_width(), self.winfo_height()))
        return left, top, right - left, bottom - top

    def _set_hot(self, part: str) -> None:
        moved = part != self.hot
        super()._set_hot(part)
        if moved and self._ready and part:
            self._tip.restart()

    # -- mouse and keyboard ----------------------------------------------------------------------------------------

    def press(self, part: str) -> None:
        tab = self._tab(part)
        if tab is not None:
            self.ribbon._tab_pressed(tab)
        elif part == "more":
            self.menu.drop()
        elif part == "fold":
            self.ribbon.folded = not self.ribbon.folded

    def _pressed_twice(self, event: tk.Event) -> None:
        if self.enabled and self.part_at(event.x, event.y).startswith("tab:"):
            self.held = ""
            self.ribbon.folded = not self.ribbon.folded
        else:
            self._pointer_pressed(event)

    def _letter(self, event: tk.Event) -> str | None:
        return self.ribbon._tips.key(event) if self.ribbon._tips is not None else None

    def _key_press(self, part: str = "main") -> str:
        if self.ribbon._tips is None and self.enabled:
            self.ribbon._enter_band()
        return "break"

    def arrow(self, way: str) -> None:
        self._by_pointer = False
        self.ribbon._end_tips(give_back=False)
        if way == "down":
            self.ribbon._enter_band()
        elif way == "up":
            stop = self.ribbon._stop_of("quick")
            if stop is not None:
                stop.focus_set()
        else:
            self.ribbon._step_tab(way)

    def put_away(self) -> None:
        self.menu.close()

    # -- drawing ------------------------------------------------------------------------------------------------------

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        spots, bar = self.spots(), self.ribbon
        joined = not bar.folded or bar.is_open
        current = next((box for part, box in spots.items() if self._tab(part) is bar.current and bar.current), None)
        if self.classic and joined:  # the edge of the band, open where the current tab goes over into it
            for left, right in (((0, current[0]), (current[2], width)) if current else ((0, width),)):
                self.create_rectangle(left, height - self.px(1), right, height, fill=palette["surface"], width=0)
        for part, box in spots.items():
            tab = self._tab(part)
            if tab is None:
                self._draw_tool(part, box, palette)
            else:
                self._draw_tab(tab, part, box, tab is bar.current, joined, palette)

    def _draw_tab(self, tab: RibbonTab, part: str, box: Box, current: bool, joined: bool, palette: dict[str, str]) -> None:
        left, _top, right, height = box
        ink, colour = self.ink(palette), palette.get(tab.colour, tab.colour)
        top = self.px(2 if current else 5) if self.classic else self.px(4)
        if self.classic:
            low = height + self.px(6) if current and joined else height - (self.px(1) if joined else 0)
            self.round_rect(left, top, right, low, self.px(6), fill=palette["window"], corners="top", relief="raised")
        else:
            tint = look.blend(self, self.backdrop(), colour, 0.13) if colour else ""
            if self.enabled and self.hot == part:
                tint = look.blend(self, tint or self.backdrop(), palette["text"], 0.13 if self.held == part else 0.07)
            if tint:
                self.round_rect(left, top, right, height - self.px(4), self.px(6), fill=tint)
        if colour:
            edge = self.px(3) if self.classic else self.px(8)
            self.create_rectangle(left + edge, top + self.px(2) * self.classic, right - edge, top + self.px(3) + self.px(2) * self.classic, fill=colour, width=0,
                                  tags="context")
        font = self.font()
        text = ctl.fit_text(font, tab.text[:200], right - left - 2 * self.px(6))
        if current and not self.classic:
            ink = palette["accent"] if self.enabled else ink
            self.create_rectangle(left + self.px(10), height - self.px(3), right - self.px(10), height, fill=ink, width=0, tags="current")
        middle = (top + height - (self.px(4) if not self.classic else 0)) / 2 + (self.px(1) if colour else 0)
        self.create_text((left + right) / 2, middle, text=text, font=font, fill=ink)
        if current:
            self.focus_line((left + self.px(2), top + self.px(2), right - self.px(2), height - self.px(4)), self.px(5), palette)

    def _draw_tool(self, part: str, box: Box, palette: dict[str, str]) -> None:
        left, _top, right, height = box
        inset = self.px(4)
        inner = (left + self.px(2), inset, right - self.px(2), height - inset)
        if self.classic:
            press.classic_button(self, *inner, palette, held=self.held == part == self.hot or part == "more" and self.menu.is_open)
        elif self.enabled and self.hot == part:
            self.round_rect(*inner, self.px(6), fill=look.blend(self, self.backdrop(), palette["text"], 0.13 if self.held == part else 0.07))
        self.chevron((left + right) / 2, height / 2, self.ink(palette), "down" if part == "more" or self.ribbon.folded else "up")


# -- what lies over the page ---------------------------------------------------------------------------------------------------


class _Band(_Still):
    """The ground the groups stand on, below the tabs."""

    def __init__(self, bar: Ribbon) -> None:
        self.ribbon = bar
        super().__init__(bar.top)

    def backdrop(self) -> str:
        return self.ribbon.ground

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        line = self.px(1)
        if self.classic and self.ribbon.is_open:
            self.round_rect(0, 0, width, height, 0, fill=palette["window"], relief="raised")
        else:
            self.create_rectangle(0, height - line, width, height, fill=palette["border"], width=0)


class _Panel(tk.Frame):
    """The box around a group that is open below its button."""

    def __init__(self, bar: Ribbon) -> None:
        self.ribbon, self.group = bar, None  # type: tuple[Ribbon, RibbonGroup | None]
        super().__init__(bar.top, borderwidth=0, highlightthickness=0)
        self.sheet = overlay.Sheet(self, radius=8)

    def restyle(self) -> None:
        palette = look.colours(self)
        tk.Frame.configure(self, background=self.ribbon.ground)
        self.sheet.paint(self.ribbon.ground, "" if overlay.classic(self) else palette["border"], "raised")


class _TipLabel(_Still):
    """The letters of one key tip."""

    def __init__(self, bar: Ribbon, text: str) -> None:
        self.ribbon, self.text = bar, text
        super().__init__(bar.top)
        font = self.font(0.92, "bold")
        self.configure(width=font.measure(text) + 2 * self.px(5), height=font.metrics("linespace") + self.px(2))

    def backdrop(self) -> str:
        return self.ribbon.ground

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        fill, ink = (look.TIP, palette["text"]) if self.classic else (palette["text"], palette["surface"])
        self.round_rect(0, 0, width, height, self.px(3), fill=fill, outline=palette["text"] if self.classic else "", width=self.px(1))
        self.create_text(width / 2, height / 2, text=self.text, font=self.font(0.92, "bold"), fill=ink)


@dataclass
class _Target:
    """What a key tip leads to. ``widget`` is where its letter shows, ``place`` the options of ``place`` in it (None: nowhere)."""

    name: str
    run: Callable[[], Any]
    widget: tk.Misc
    place: dict[str, Any] | None
    enabled: bool = True
    key: str = ""
    wanted: str = ""
    letters: str = ""


class _KeyTips:
    """The letters that show now. ``stage`` is ``tabs``, ``tab`` (the commands of the current one) or ``group`` (one in a panel)."""

    def __init__(self, bar: Ribbon) -> None:
        self.ribbon, self.stage, self.typed = bar, "tabs", ""
        self.labels: list[_TipLabel] = []

    # -- what there is -----------------------------------------------------------------------------------------

    def targets(self) -> list[_Target]:
        """The targets of the stage with their keys. A disabled one keeps its key, so that the others do not change, and is left out."""
        found = self._tabs() if self.stage == "tabs" else self._commands()
        for target, key in zip(found, assign_keys([(target.wanted, target.letters) for target in found])):
            target.key = key
        if self.stage != "tabs":
            group = self.ribbon.panel.group
            inside = [target for target in found if target.place is not None and (group is None or _inside(str(target.widget), group))]
            found = inside
        return [target for target in found if target.enabled and target.key.startswith(self.typed) and target.key]

    def _tabs(self) -> list[_Target]:
        bar, found = self.ribbon, []
        spots = bar.strip.spots()
        for number, tab in enumerate(bar._tabs):
            if tab.visible:
                box = spots.get(f"tab:{number}")
                place = {"x": (box[0] + box[2]) // 2, "rely": 0.82, "anchor": "center"} if box else None
                found.append(_Target(tab.text, lambda tab=tab: self._open_tab(tab), bar.strip, place, wanted=tab.key, letters=tab.text))
        for number, part in enumerate(bar.quick.parts):
            found += self._of_command(part, part.key, f"{number + 1 if number < 9 else ''}{part.text}", part not in bar.quick.hidden)
        return found

    def _commands(self) -> list[_Target]:
        bar, found = self.ribbon, []
        groups = bar.current.groups if bar.current is not None else []
        for group in groups:
            for item in group._items:
                if isinstance(item.widget, RibbonButton):
                    found += self._of_command(item.widget, item.key, item.widget.mnemonic + item.widget.text, group.shown)
                else:
                    name = item.widget.winfo_class()
                    found.append(_Target(name, lambda widget=item.widget: self._to_widget(widget), item.widget, {"x": 0, "rely": 0.8, "anchor": "w"}
                                         if group.shown else None, wanted=item.key))
        for group in groups:
            place = {"relx": 0.5, "rely": 0.8, "anchor": "center"} if group.level == BUTTON else None
            found.append(_Target(group.text, lambda group=group: self._open_group(group), group.button, place, group.button.enabled, wanted=group.key,
                                 letters=group.text))
        rest = any(group.level == HIDDEN for group in groups)
        found.append(_Target("More", lambda: self._leave(lambda: bar.more.open_menu(first=True)), bar.more,
                             {"relx": 0.5, "rely": 0.8, "anchor": "center"} if rest else None, letters="More"))
        return found

    def _of_command(self, part: RibbonButton, key: str, letters: str, shown: bool) -> list[_Target]:
        """A command, and a second target for the menu of a split button."""
        small = part.rows_of(part.mode) == 1
        place: dict[str, Any] = {"x": look.px(part, 14), "rely": 0.75, "anchor": "center"} if small else {"relx": 0.5, "rely": 0.8, "anchor": "center"}
        opens = part.kind == "menu"
        name = part.text or part.icon
        run = (lambda: part.open_menu(first=True)) if opens else part.invoke
        found = [_Target(name, lambda: self._leave(run), part, place if shown else None, part.enabled, wanted=key, letters=letters)]
        if part.kind == "split":
            beside = {"relx": 1.0, "x": -look.px(part, 8), "rely": 0.75 if small else 0.8, "anchor": "center"}
            if not small:
                found[0].place = {"relx": 0.5, "rely": 0.25, "anchor": "center"} if shown else None
            found.append(_Target(name, lambda: self._leave(lambda: part.open_menu(first=True)), part, beside if shown else None, part.enabled, letters=part.text))
        return found

    # -- what they do ----------------------------------------------------------------------------------------------

    def _leave(self, then: Callable[[], Any]) -> None:
        self.ribbon._end_tips()
        then()

    def _to_widget(self, widget: tk.Misc) -> None:
        self.ribbon._end_tips(give_back=False)
        _focus_first(widget)

    def _open_tab(self, tab: RibbonTab) -> None:
        self.ribbon._select(tab)
        self.ribbon._open_band()
        self.go("tab")

    def _open_group(self, group: RibbonGroup) -> None:
        self.ribbon._open_panel(group)
        self.go("group")

    def go(self, stage: str) -> None:
        self.stage, self.typed = stage, ""
        self.show()

    def back(self) -> None:
        if self.typed:
            self.go(self.stage)
        elif self.stage == "group":
            self.ribbon._close_panel()
            self.go("tab")
        elif self.stage == "tab":
            self.ribbon._close_band()
            self.go("tabs")
        else:
            self.ribbon._end_tips()

    def key(self, event: tk.Event) -> str:
        char = event.keysym if len(event.keysym) == 1 else event.char
        if char and char.isalnum():
            typed = self.typed + char.upper()
            fitting = [target for target in self.targets() if target.key.startswith(typed)]
            exact = next((target for target in fitting if target.key == typed), None)
            if exact is not None:
                exact.run()
            elif fitting:
                self.typed = typed
                self.show()
        return "break"

    # -- showing -------------------------------------------------------------------------------------------------------

    def show(self) -> None:
        self.clear()
        self.ribbon._flush()
        for target in self.targets():
            if target.place is not None:
                label = _TipLabel(self.ribbon, target.key)
                label.place(in_=target.widget, **target.place)
                self.labels.append(label)
        self.lift()

    def lift(self) -> None:
        for label in self.labels:
            if look.alive(label):
                tk.Misc.lift(label)

    def clear(self) -> None:
        labels, self.labels = self.labels, []
        for label in labels:
            label.destroy()


def _focus_first(widget: tk.Misc) -> None:
    """The keyboard to a widget, or to the first in a plain frame that takes it."""
    if widget.winfo_class() in ("Frame", "TFrame", "Labelframe", "TLabelframe") and widget.winfo_children():
        following = widget.tk_focusNext()
        if following is not None and _inside(str(following), widget):
            following.focus_set()
            return
    widget.focus_set()


# -- the ribbon --------------------------------------------------------------------------------------------------------------------


class Ribbon(look.StateOption, look.Watchable, tk.Frame):
    """See the module text. ``value`` is the name of the current tab, "" when no tab is visible; ``folded`` tells whether only the
    tabs show, ``is_open`` whether a tab of a folded ribbon is open over the page."""

    on_fold: Callable[[bool], Any] | None = None

    def __init__(self, master: tk.Misc, state: str = "normal", **options: Any) -> None:
        state = self._check_state(state)
        super().__init__(master, borderwidth=0, highlightthickness=0, **options)
        self._init_watch()
        self._init_state(state)
        self.top = self.winfo_toplevel()
        self.sizes = _Sizes.of(self)
        self._tabs: list[RibbonTab] = []
        self._current: RibbonTab | None = None
        self._plain: RibbonTab | None = None  # the last ordinary tab, for when a contextual one goes
        self._folded = self._open = self._queued = False
        self._system = windows._system(self)
        self._tips: _KeyTips | None = None
        self._alt_alone = False
        self._ours = False  # whether the keyboard was last seen in the ribbon
        self._outside = ""  # and the last widget beside it that had it
        self._stops: dict[str, _Part | None] = {}
        self._quick_high = 0
        self.quick = QuickAccess(self)
        self.strip = _Strip(self)
        self.band = _Band(self)
        self.more = RibbonButton(self.band, self, "menu", "More", None, "more", True, items=self._hidden_groups)
        self.panel = _Panel(self)
        self._extra: list[tuple[str, str]] = []  # bindings of the window while something is open over the page
        self._hear()
        self.bind("<Configure>", lambda _event: self._arrange_later(), add="+")
        self.bind("<Visibility>", self._seen, add="+")
        self.bind("<Unmap>", lambda _event: self._close_all(), add="+")
        self.bind("<Destroy>", self._gone, add="+")
        look.follow(self, self.restyle)
        self.restyle()

    # -- the tabs ---------------------------------------------------------------------------------------------------

    @property
    def tabs(self) -> list[RibbonTab]:
        return list(self._tabs)

    @property
    def current(self) -> RibbonTab | None:
        return self._current

    def tab(self, name: str) -> RibbonTab:
        """The tab with this name."""
        found = next((tab for tab in self._tabs if tab.name == name), None)
        if found is None:
            raise KeyError(f"no tab is called {name!r}")
        return found

    def add_tab(self, text: str, name: str = "", key: str = "", colour: str = "", visible: bool = True) -> RibbonTab:
        """Append a tab. ``name`` is what ``value`` calls it (the text when left out), ``colour`` makes it a contextual one: the name of a
        colour of the palette, such as ``warning``, or a colour. The first visible tab is the current one."""
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"text must name the tab, not {text!r}")
        name = str(name) or text
        if any(tab.name == name for tab in self._tabs):
            raise ValueError(f"name must be new, and there is a tab {name!r}")
        tab = RibbonTab(self, text, name, _check_key(key, self._top_keys()), _check_colour(self, colour), bool(visible))
        self._tabs.append(tab)
        if self._current is None and tab.visible:
            self._current = tab
            self._plain = None if tab.colour else tab
        self.strip.invalidate()
        self._arrange_later()
        return tab

    def remove_tab(self, tab: RibbonTab) -> None:
        """Remove a tab with its groups."""
        if tab not in self._tabs:
            raise ValueError(f"tab must be one of this ribbon, not {tab!r}")
        self._tabs.remove(tab)
        self._tabs_changed()
        for group in list(tab.groups):
            group.destroy()

    def _top_keys(self) -> list[str]:
        return [key for key in (*(tab.key for tab in self._tabs), *(item.key for item in self.quick._items)) if key]

    @property
    def value(self) -> str:
        return self._current.name if self._current is not None else ""

    @value.setter
    def value(self, name: str) -> None:
        tab = next((tab for tab in self._tabs if tab.name == name), None)
        if tab is None or not tab.visible:
            raise ValueError(f"value must be the name of a visible tab, and {name!r} is {'hidden' if tab else 'none'}")
        self._select(tab)

    def _tabs_changed(self) -> None:
        """A tab was shown, hidden or removed: the current one has to be one that is there."""
        there = [tab for tab in self._tabs if tab.visible]
        if self._current not in there:
            self._select(self._plain if self._plain in there else there[0] if there else None)
        self.strip.invalidate()
        self._arrange_later()

    def _select(self, tab: RibbonTab | None) -> None:
        if tab is self._current:
            return
        self._close_panel()
        self._current = tab
        if tab is None:
            self._close_band()
        elif not tab.colour:
            self._plain = tab
        self._stops.pop("band", None)
        self.strip.invalidate()
        self._arrange()
        self.event_generate("<<RibbonTabChanged>>")
        self._changed()

    def _tab_pressed(self, tab: RibbonTab) -> None:
        """What a click on a tab does: while the ribbon is folded it opens the tab over the page, or closes it."""
        self._end_tips()
        again = tab is self._current and self._open
        self._select(tab)
        if self._folded and look.alive(self):
            self._close_band() if again else self._open_band()

    def _step_tab(self, way: str) -> None:
        there = [tab for tab in self._tabs if tab.visible]
        if there and self._current in there and self.enabled:
            now = there.index(self._current)
            self._select(there[{"left": max(0, now - 1), "right": min(len(there) - 1, now + 1), "home": 0}.get(way, -1)])

    # -- folding -------------------------------------------------------------------------------------------------------

    @property
    def folded(self) -> bool:
        return self._folded

    @folded.setter
    def folded(self, folded: Any) -> None:
        if bool(folded) == self._folded:
            return
        self._close_all()
        self._folded = bool(folded)
        self.strip.invalidate()
        self._arrange()
        self.event_generate("<<RibbonFolded>>")
        if self.on_fold is not None and look.alive(self):
            self.on_fold(self._folded)

    @property
    def is_open(self) -> bool:
        return self._open

    def _open_band(self) -> None:
        """Show the band of a folded ribbon over the page."""
        if self._folded and not self._open and self._current is not None and self.winfo_viewable():
            self._open = True
            self._watch_window()
            self._arrange()
            self.band.invalidate()
            self.strip.invalidate()

    def _close_band(self) -> None:
        if not self._open:
            return
        self._close_panel()
        self._open = False
        self._watch_window()
        self._arrange()
        self.strip.invalidate()

    # -- a group in a panel -----------------------------------------------------------------------------------------------

    def _hidden_groups(self) -> list[MenuItem]:
        return [MenuItem(group.text or "Group", lambda group=group: self._reopen(group), group.icon) for group in self._groups() if group.level == HIDDEN]

    def _reopen(self, group: RibbonGroup) -> None:
        """The menu that lists the group closed the band of a folded ribbon when it was used."""
        self._open_band()
        self._open_panel(group)

    def _groups(self) -> list[RibbonGroup]:
        return list(self._current.groups) if self._current is not None else []

    def _toggle_panel(self, group: RibbonGroup, keyboard: bool = False) -> None:
        if self.panel.group is group:
            self._close_panel()
            return
        self._open_panel(group)
        if keyboard:
            self.update_idletasks()  # what is not mapped cannot take the keyboard
            self._focus_stop("panel", group)

    def _open_panel(self, group: RibbonGroup) -> None:
        if group.level < BUTTON or not self.enabled:
            return
        self._close_panel()
        self.panel.group = group
        self._watch_window()
        self._arrange()
        group.button.invalidate()
        group.face.invalidate()

    def _close_panel(self) -> None:
        group, self.panel.group = self.panel.group, None
        if group is None:
            return
        self.panel.place_forget()
        self._watch_window()
        if look.alive(group):
            group.hide()
            group.face.invalidate()
            if look.alive(group.button):
                group.button.invalidate()
        self._stops.pop("panel", None)

    def _put_panel(self) -> None:
        """Place the panel below its button, inside the window."""
        group, top = self.panel.group, self.top
        if group is None:
            return
        room, tall, edge = top.winfo_width(), top.winfo_height(), 2 * self.panel.sheet.inset
        level = next((level for level in (FULL, SMALL, ICONS) if group.plan(level)[0] + edge <= room), ICONS)
        wide, high = group.plan(level)[0] + edge, self.sizes.group + edge
        x = self.winfo_rootx() - top.winfo_rootx() + self._panel_x
        y = self.winfo_rooty() - top.winfo_rooty() + self._quick_high + self.sizes.strip + self.sizes.band
        x, y = max(0, min(x, room - wide)), max(0, min(y, tall - high))
        self.panel.place(x=x, y=y, width=wide, height=high)
        tk.Misc.lift(self.panel)
        group.show_in(self.panel, self.panel.sheet.inset, self.panel.sheet.inset, level)
        self.panel.sheet.cover(overlay.behind(top, x + top.winfo_rootx(), y + top.winfo_rooty(), wide, high, (self.panel, group)))

    # -- what closes them ------------------------------------------------------------------------------------------------

    def _close_all(self) -> None:
        self._end_tips()
        self._close_panel()
        self._close_band()

    def _dismiss(self) -> None:
        """A command runs: what is open over the page closes, and the keyboard goes back to the page if it was in there."""
        self._end_tips()
        if self._open or self.panel.group is not None:
            inside = self._keyboard_in_band()
            self._close_all()
            if inside:
                self._give_back()

    def _back(self) -> None:
        """One step back, as Escape does."""
        if self._tips is not None:
            self._tips.back()
            return
        group, inside = self.panel.group, self._keyboard_in(self) or self._keyboard_in_band()
        if group is not None:
            opener = group.button if group.level == BUTTON else self.more
            self._close_panel()
            if inside:
                opener.focus_set()
        elif self._open:
            self._close_band()
            if inside:
                self.strip.focus_set()
        elif inside:
            self._give_back()

    def _watch_window(self) -> None:
        """While something is open over the page: Tk runs only the most exact binding of a window, so a click also has to be heard where
        the program binds ``<ButtonPress-1>``. A drawer below waits for its turn with Escape."""
        floats, opened = navigation._floats(self.top), self._open or self.panel.group is not None
        if opened == (self.band in floats):
            return
        if opened:
            floats.append(self.band)
            for number in (1, 2, 3):
                sequence = f"<ButtonPress-{number}>"
                if self.top.bind(sequence):
                    self._extra.append((sequence, self.top.bind(sequence, self._pressed, add="+")))
        else:
            floats.remove(self.band)
            self._drop_extra()

    def _drop_extra(self) -> None:
        extra, self._extra = self._extra, []
        for sequence, name in extra:
            look.unbind(self.top, sequence, name)

    def _pressed(self, event: tk.Event) -> None:
        """The mouse went down somewhere in the window."""
        path = str(event.widget)
        self._alt_alone = False
        if self._tips is not None:
            self._end_tips(give_back=self._keyboard_in(self.strip))
        group = self.panel.group
        if group is not None and not any(_inside(path, part) for part in (self.panel, group, group.button, self.more)):
            self._leave_open(self._close_panel)
        if self._open and not self._owns(path):
            self._leave_open(self._close_band)

    def _leave_open(self, close: Callable[[], None]) -> None:
        inside = self._keyboard_in_band()
        close()
        if inside:
            self._give_back()

    def _escape(self, _event: tk.Event) -> str | None:
        if navigation._floats(self.top)[-1:] != [self.band]:
            return None
        self._back()
        return "break"

    # -- layout --------------------------------------------------------------------------------------------------------------

    @property
    def ground(self) -> str:
        """The colour the commands stand on."""
        return look.colours(self)["window" if overlay.classic(self) else "surface"]

    def restyle(self) -> None:
        self.sizes = _Sizes.of(self)
        back = windows._bar_colour(self)
        tk.Frame.configure(self, background=back)
        tk.Frame.configure(self.quick, background=back)
        tk.Canvas.configure(self.band, background=self.ground)
        for part in (*self.quick.parts, self.quick.more, self.more):
            part.restyle()
        for tab in self._tabs:
            for group in tab.groups:
                group.restyle()
        self.panel.restyle()
        self.strip.invalidate()
        self._arrange_later()

    def _arrange_later(self) -> None:
        if not self._queued and look.alive(self):
            self._queued = True
            look.later(self, self._flush)

    def _flush(self) -> None:
        if self._queued:
            self._arrange()

    def _whole(self) -> bool:
        """Whether all of the ribbon is there: when a window closes its parts go one by one."""
        return all(look.alive(part) for part in (self, self.quick, self.strip, self.band, self.panel, self.more))

    def _arrange(self) -> None:
        self._queued = False
        if not self._whole():
            return
        sizes, edge = self.sizes, look.px(self, 4)
        gap = look.px(self, 3) if overlay.classic(self) else 0
        wanted = max((sum(group.widths()[FULL] + gap for group in tab.groups) for tab in self._tabs), default=0) + 2 * edge
        wanted = min(max(wanted, look.px(self, 200)), self.winfo_screenwidth())
        room = self.winfo_width() if self.winfo_width() > 1 else wanted
        self._quick_high = sizes.quick if self.quick._items else 0
        if self._quick_high:
            self.quick.place(x=0, y=0, relwidth=1, height=self._quick_high)
            self.quick.arrange(room)
        else:
            self.quick.place_forget()
        self.strip.place(x=0, y=self._quick_high, relwidth=1, height=sizes.strip)
        head = self._quick_high + sizes.strip
        tk.Frame.configure(self, width=wanted, height=head + (0 if self._folded else sizes.band))
        shown = not self._folded or self._open
        for tab in self._tabs:
            if tab is not self._current or not shown:
                for group in tab.groups:
                    group.hide()
                    group.button.place_forget()
        if shown:
            self.band.place(in_=self, x=0, y=head, relwidth=1, height=sizes.band)
            tk.Misc.lift(self.band) if self._open else tk.Misc.lift(self.band, self)
            self._arrange_groups(room - 2 * edge, edge, gap)
        else:
            self.band.place_forget()
        self._put_panel()
        if self._tips is not None:
            self._tips.lift()
        self._rove()

    def _arrange_groups(self, room: int, edge: int, gap: int) -> None:
        groups, above = self._groups(), look.px(self, 3)
        widths = [group.widths() for group in groups]
        levels = fit_levels(widths, room, gap)
        sizes = [width[level] for width, level in zip(widths, levels)]
        count = len(groups)
        if sum(sizes) + gap * max(0, count - 1) > room:  # not even as buttons: the last ones go into a menu
            left, count = room - self.more.wide("large"), 0
            while count < len(groups) and sizes[count] + gap <= left:
                left -= sizes[count] + gap
                count += 1
        x, self._panel_x = edge, edge
        for number, group in enumerate(groups):
            group.level = levels[number] if number < count else HIDDEN
            if group.level < BUTTON and self.panel.group is group:
                self._close_panel()  # it has room again
            if group.level == BUTTON:
                group.button.place(x=x, y=above, width=sizes[number], height=self.sizes.group)
            else:
                group.button.place_forget()
            if group.level < BUTTON:
                group.show_in(self.band, x, above, group.level)
            elif self.panel.group is not group:
                group.hide()
            if self.panel.group is group:
                self._panel_x = x
            if number < count:
                x += sizes[number] + gap
        if count < len(groups):
            self.more.place(x=x, y=above, width=self.more.wide("large"), height=self.sizes.group)
        else:
            self.more.put_away()
            self.more.place_forget()

    def _seen(self, event: tk.Event) -> None:
        """The band covers the ribbon, so a ribbon that can be seen whole was raised with the page it is on: follow it."""
        if event.widget is self and str(event.state) == "VisibilityUnobscured" and not self._folded and self._whole():
            tk.Misc.lift(self.band, self)
            for group in self._groups():
                if group.shown and not group.is_open:
                    tk.Misc.lift(group, self.band)

    # -- the keyboard: where Tab and the arrow keys lead -----------------------------------------------------------------------

    def _reach(self) -> dict[str, list[_Part]]:
        """The rows of commands that the arrow keys move in."""
        rows: dict[str, list[_Part]] = {"quick": [], "band": [], "panel": []}
        if self._quick_high:
            rows["quick"] = [part for part in self.quick.parts if part not in self.quick.hidden] + ([self.quick.more] if self.quick.hidden else [])
        if not self._folded or self._open:
            for group in self._groups():
                rows["band"] += group.parts if group.level < BUTTON else [group.button] if group.level == BUTTON else []
            if any(group.level == HIDDEN for group in self._groups()):
                rows["band"].append(self.more)
        if self.panel.group is not None:
            rows["panel"] = list(self.panel.group.parts)
        return {name: [part for part in parts if look.alive(part) and part.enabled] for name, parts in rows.items()}

    def _rove(self) -> None:
        """Give one part of each row the Tab stop."""
        if not self._whole():
            return
        rows = self._reach()
        for name, parts in rows.items():
            if self._stops.get(name) not in parts:
                self._stops[name] = parts[0] if parts else None
        stops = [self._stops[name] for name in rows]
        everything = [*self.quick.parts, self.quick.more, self.more]
        for tab in self._tabs:
            for group in tab.groups:
                everything += [group.button, *group.parts]
        for part in everything:
            wanted = 1 if part in stops else 0
            if look.alive(part) and str(tk.Canvas.cget(part, "takefocus")) != str(wanted):
                tk.Canvas.configure(part, takefocus=wanted)
        tk.Canvas.configure(self.strip, takefocus=1 if self.enabled else 0)
        focus = str(self.tk.call("focus"))
        if any(str(part) == focus for part in everything) and not any(str(part) == focus for parts in rows.values() for part in parts):
            (self._stops["band"] or self.strip).focus_set()  # the command with the keyboard went out of reach

    def _stop_of(self, name: str) -> _Part | None:
        self._rove()
        return self._stops.get(name)

    def _stop_at(self, part: _Part) -> None:
        for name, parts in self._reach().items():
            if part in parts:
                self._stops[name] = part
        self._rove()

    def _move(self, part: _Part, way: str) -> None:
        """An arrow key in a row of commands."""
        name, parts = next(((name, parts) for name, parts in self._reach().items() if part in parts), ("", []))
        if not parts:
            return
        part._by_pointer = False
        if way in ("home", "end"):
            parts[0 if way == "home" else -1].focus_set()
            return
        following = _neighbour(part, parts, way)
        if following is not None:
            following.focus_set()
        elif way == "up" and name == "band" or way == "down" and name == "quick":
            self.strip.focus_set()
        elif way == "down":
            part.open_down()

    def _enter_band(self) -> None:
        """From the tabs to the commands. A folded ribbon opens."""
        self._open_band()
        self.update_idletasks()
        if self._whole() and (self._open or not self._folded):
            self._focus_stop("band", *self._groups())

    def _focus_stop(self, name: str, *groups: RibbonGroup) -> None:
        stop = self._stop_of(name)
        if stop is not None:
            stop.focus_set()
            return
        own = next((item.widget for group in groups if group.shown for item in group._items if not isinstance(item.widget, RibbonButton)), None)
        if own is not None:
            _focus_first(own)

    def _tab_on(self) -> str | None:
        """Tab in the row of tabs goes to the commands, wherever Tk has them in its order."""
        self._end_tips(give_back=False)
        stop = self._stop_of("band")
        if stop is None:
            return None
        stop.focus_set()
        return "break"

    def _tab_back(self, part: _Part) -> str | None:
        if part not in self._reach()["band"]:
            return None
        self.strip.focus_set()
        return "break"

    def _owns(self, path: str) -> bool:
        return any(_inside(path, part) for part in (self, self.band, self.panel, *(group for tab in self._tabs for group in tab.groups)))

    def _keyboard_in(self, widget: tk.Misc) -> bool:
        return _inside(str(self.tk.call("focus")), widget)

    def _keyboard_in_band(self) -> bool:
        return any(self._keyboard_in(part) for part in (self.band, *self._groups()))

    def _focus_path(self, path: str, force: bool = False) -> None:
        """The keyboard to a widget by its path, or to the window when that widget is gone or hidden."""
        there = bool(path) and bool(int(self.tk.call("winfo", "exists", path))) and bool(int(self.tk.call("winfo", "viewable", path)))
        self.tk.call("focus", *(("-force",) if force else ()), path if there else str(self.top))

    def _give_back(self) -> None:
        """The keyboard goes back to the page."""
        self._ours = False  # see _focus_moved: this is no reason to close anything
        self._focus_path(self._outside)

    def _focus_moved(self, event: tk.Event) -> None:
        """Remember who has the keyboard. When it went elsewhere in the page, what is open over the page closes; when a menu gave it back
        to where it was, that stays."""
        self._claim(event.widget)
        path = str(self.tk.call("focus"))
        if not path or str(self.tk.call("winfo", "toplevel", path)) != str(self.top):
            return
        if self._owns(path):
            self._ours = True
            return
        moved = self._ours or path != self._outside
        self._ours, self._outside = False, path
        if moved and (self._open or self.panel.group is not None):
            self._close_all()

    # -- the keyboard: Alt, F10 and the letters -----------------------------------------------------------------------------------

    def _hear(self) -> None:
        """A binding tag on whatever widget has the keyboard tells whether Alt was pressed alone, also when the widget keeps its keys to
        itself. The rest are bindings of the window."""
        self._tag = f"TkraftRibbon{id(self)}"
        self._heard = [("<KeyPress>", self._note_key), ("<ButtonPress>", self._forget_alt), ("<FocusOut>", self._forget_alt)]
        found = [("<FocusIn>", self._focus_moved), ("<ButtonPress>", self._pressed), ("<Escape>", self._escape),
                 ("<Control-F1>", lambda _event: self._fold_key()), ("<F10>", lambda _event: self._tips_key())]
        if self._system != "aqua":  # there Option types letters
            self._heard += [(f"<KeyRelease-{key}>", self._alt_released) for key in windows._ALT_KEYS]
            found.append(("<Alt-KeyPress>", self._alt_letter))
        self._commands = [self.bind_class(self._tag, sequence, call) for sequence, call in self._heard]
        self._bindings = [(sequence, self.top.bind(sequence, call, add="+")) for sequence, call in found]
        focus = windows._focused(self.top)
        if focus is not None and focus.winfo_toplevel() is self.top:
            self._outside = str(focus)
            self._claim(focus)

    def _claim(self, widget: Any) -> None:
        if isinstance(widget, tk.Misc) and str(self.top) in widget.bindtags() and widget.bindtags()[0] != self._tag:
            widget.bindtags((self._tag, *(tag for tag in widget.bindtags() if tag != self._tag)))

    def _note_key(self, event: tk.Event) -> None:
        self._alt_alone = event.keysym in windows._ALT_KEYS and not windows._held(event, self._system) - {"Alt"}

    def _forget_alt(self, _event: tk.Event) -> None:
        self._alt_alone = False

    def _alt_released(self, _event: tk.Event) -> str | None:
        alone, self._alt_alone = self._alt_alone, False
        return self._tips_key() if alone else None

    def _tips_key(self) -> str | None:
        if self._tips is not None:
            self._dismiss()
            return "break"
        return "break" if self.show_key_tips() else None

    def _fold_key(self) -> str | None:
        if not self._ready_for_keys():
            return None
        self.folded = not self._folded
        return "break"

    def _alt_letter(self, event: tk.Event) -> str | None:
        """Alt with the letter of a tab. A binding of the program for the same keys is more exact, and Tk runs that one instead."""
        char = event.keysym if len(event.keysym) == 1 else event.char
        if not self._ready_for_keys() or not char or not char.isalnum() or "Control" in windows._held(event, self._system):
            return None
        if self._tips is None:
            if not any(target.key.startswith(char.upper()) for target in _KeyTips(self).targets()):
                return None
            self.show_key_tips()
        return self._tips.key(event) if self._tips is not None else None

    def _ready_for_keys(self) -> bool:
        """Whether the ribbon can be used: it shows, and no dialog holds the input of the application."""
        holder = str(self.tk.call("grab", "current", str(self.top)))
        blocked = bool(holder) and str(self.tk.call("winfo", "toplevel", holder)) != str(self.top)
        return self.enabled and bool(self.winfo_viewable()) and not blocked

    @property
    def key_tips(self) -> dict[str, str]:
        """The letters that show now and what they stand for; empty when they do not."""
        return {target.key: target.name for target in self._tips.targets()} if self._tips is not None else {}

    def show_key_tips(self) -> bool:
        """Show the letters of the tabs, as Alt does. False when the ribbon is hidden or disabled."""
        if self._tips is not None:
            return True
        if not self._ready_for_keys():
            return False
        self._close_all()
        self._tips = _KeyTips(self)
        self.strip.focus_set()
        self._tips.show()
        return True

    def _end_tips(self, give_back: bool = True) -> None:
        tips, self._tips = self._tips, None
        if tips is not None:
            tips.clear()
            if give_back:
                self._give_back()

    # -- state and the end ------------------------------------------------------------------------------------------------------------

    def _apply_enabled(self) -> None:
        if not self._enabled:
            inside = self._keyboard_in(self) or self._keyboard_in_band()
            self._close_all()
            if inside:
                self._give_back()
        for part in (self.strip, self.quick.more, self.more, *self.quick.parts):
            part._apply_enabled()
            part.invalidate()
        for tab in self._tabs:
            for group in tab.groups:
                group.face.invalidate()
                for part in (group.button, *group.parts):
                    part.put_away()
                    part._apply_enabled()
                    part.invalidate()

    def _gone(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        tips, self._tips = self._tips, None
        self._open, self.panel.group = False, None
        floats = navigation._floats(self.top)
        if self.band in floats:
            floats.remove(self.band)
        self._drop_extra()
        for sequence, name in self._bindings:
            look.unbind(self.top, sequence, name)
        for sequence, _call in self._heard:
            self.unbind_class(self._tag, sequence)
        look.drop_commands(self, self._commands)
        groups = [group for tab in self._tabs for group in tab.groups]
        for part in (*(tips.labels if tips is not None else ()), *groups, self.panel, self.band):
            if look.alive(part):
                part.destroy()


def _neighbour(part: _Part, parts: Sequence[_Part], way: str) -> _Part | None:
    """The part an arrow key leads to: sideways the nearest column, its first part beside this one or else the closest one; up and down
    the nearest part above or below."""
    def box(one: _Part) -> Box:
        left, top = one.winfo_rootx(), one.winfo_rooty()
        return left, top, left + one.winfo_width(), top + one.winfo_height()

    left, top, right, bottom = box(part)
    others = [(box(other), other) for other in parts if other is not part]
    if way in ("left", "right"):
        beside = [(place, other) for place, other in others if (place[0] >= right - 1 if way == "right" else place[2] <= left + 1)]
        if not beside:
            return None
        edge = min(place[0] for place, _other in beside) if way == "right" else max(place[0] for place, _other in beside)
        column = sorted(((place, other) for place, other in beside if abs(place[0] - edge) <= 1), key=lambda pair: pair[0][1])
        level = [other for place, other in column if place[1] < bottom and place[3] > top]
        return level[0] if level else min(column, key=lambda pair: abs(pair[0][1] + pair[0][3] - top - bottom))[1]
    beyond = [(place, other) for place, other in others if place[0] < right and place[2] > left
              and (place[1] >= bottom - 1 if way == "down" else place[3] <= top + 1)]
    if not beyond:
        return None
    return min(beyond, key=lambda pair: (abs(pair[0][1] - top), abs(pair[0][0] - left)))[1]


__all__ = ["BUTTON", "Choice", "FULL", "HIDDEN", "ICONS", "QuickAccess", "Ribbon", "RibbonButton", "RibbonGallery", "RibbonGroup", "RibbonTab", "SMALL",
           "assign_keys", "fit_levels"]
