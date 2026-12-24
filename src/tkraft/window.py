"""The parts of a main window: MenuBar, StatusBar, AppWindow and SplashScreen. Standard library only.

    app = AppWindow(root, "Notes", settings=Settings(root, app_name="Notes"), min_size=(560, 360))
    app.on_close = lambda: not app.modified or ask_to_discard()      # False keeps the window open

    save = Action(root, "&Save", shortcut="<Control-s>")
    file = app.menu_bar.add_menu("&File", [
        MenuItem("Open...", open_file, icon="folder", shortcut="Ctrl+O"),
        ActionItem(save, icon="save"),                               # or the Action itself, without an icon
        MenuItem("Recent", items=[MenuItem("letter.txt", open_letter)]),
        "-",
        MenuItem("Quit", app.close, shortcut="Ctrl+Q"),
    ])
    app.menu_bar.add_menu("&View", [MenuItem("Word wrap", checked=wrap_variable),
                                    RadioItem("Small", variable=size, value=10), RadioItem("Large", variable=size, value=14)])
    app.toolbar.add_button("save", "Save", save.invoke)
    Editor(app.body).pack(fill="both", expand=True)

    ready = app.status_bar.add_panel("Ready", width="stretch")
    place = app.status_bar.add_panel("Ln 1, Col 1", width=120, command=go_to_line)
    app.status_bar.add_widget(ProgressBar(app.status_bar), width=120)
    app.status_bar.show_message("Saved", 3000)                       # then "Ready" again
    app.modified = True                                              # "* Notes" in the title bar

    root.withdraw()                                                  # the main window waits until the start is done
    splash = SplashScreen(root, "Notes", image="logo.png")
    splash.on_close = root.deiconify
    splash.update("Reading the notes", 0.4)
    splash.close()

F10 or Alt alone goes to the menu bar and Alt with an underlined letter opens that menu. A shortcut in a menu is also
bound in the window: it runs before the widget with the keyboard sees the key, so Ctrl+O in a text does not add a line
as well. A key that types or edits (a letter, Delete, Home) is left to entries and texts.
"""

from __future__ import annotations

import re
import sys
import time
import tkinter as tk
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, replace
from tkinter import ttk
from typing import Any

from . import ctl as ctl
from . import icons as icons
from . import imaging as imaging
from . import look as look
from . import navigation as navigation
from . import overlay as overlay
from . import paint as paint
from .actions import Action, describe_shortcut, split_caption
from .feedback import ProgressBar
from .navigation import MenuItem, PopupMenu, Toolbar
from .settings import Settings
from .tooltip import Tooltip

SEPARATOR = navigation.SEPARATOR
PANEL_WIDTHS = ("text", "stretch")
MESSAGE_MS = 4000
MODIFIED_MARK = "* "
_TYPING_CLASSES = ("Entry", "TEntry", "Text", "Spinbox", "TSpinbox", "TCombobox")
_ALT_KEYS = ("Alt_L", "Alt_R")
SHIFTED_TAB = "ISO_Left_Tab"  # what X11 calls Tab with Shift


def _system(widget: tk.Misc) -> str:
    return str(widget.tk.call("tk", "windowingsystem"))


def _focused(widget: tk.Misc) -> tk.Misc | None:
    try:
        return widget.focus_get()
    except (KeyError, tk.TclError):  # the list of a combobox is unknown to tkinter
        return None


# -- shortcuts ------------------------------------------------------------------------------------------------

_MODIFIERS = {"ctrl": "Control", "control": "Control", "shift": "Shift", "alt": "Alt", "option": "Alt", "cmd": "Command", "command": "Command"}
_KEYS = {"enter": "Return", "return": "Return", "esc": "Escape", "escape": "Escape", "del": "Delete", "delete": "Delete", "ins": "Insert",
         "insert": "Insert", "pgup": "Prior", "pageup": "Prior", "page up": "Prior", "pgdn": "Next", "pagedown": "Next", "page down": "Next",
         "space": "space", "tab": "Tab", "backspace": "BackSpace", "left": "Left", "right": "Right", "up": "Up", "down": "Down",
         "home": "Home", "end": "End", "plus": "plus", "minus": "minus"}
_SIGNS = {"+": "plus", "-": "minus", ",": "comma", ".": "period", "/": "slash", "\\": "backslash", ";": "semicolon", ":": "colon", "=": "equal",
          "?": "question", "!": "exclam", "'": "apostrophe", '"': "quotedbl", "`": "grave", "[": "bracketleft", "]": "bracketright", "*": "asterisk",
          "#": "numbersign", "<": "less", ">": "greater", "_": "underscore", "&": "ampersand", "%": "percent", "@": "at", "$": "dollar"}


@dataclass(frozen=True)
class _Shortcut:
    held: frozenset[str]
    key: str

    @property
    def types(self) -> bool:
        """Whether an entry or a text uses the key itself."""
        return self.held <= {"Shift"} and self.key != "Escape" and re.fullmatch(r"F\d+", self.key) is None

    def sequences(self) -> list[str]:
        # Without Shift: the letter comes in capitals with Shift and with Caps Lock, so the handler has to look anyway.
        start = "<" + "".join(f"{name}-" for name in sorted(self.held - {"Shift"})) + "Key-"
        keys = {self.key, self.key.upper()} if len(self.key) == 1 else {self.key}
        return [f"{start}{key}>" for key in sorted(keys)]

    def fits(self, held: frozenset[str], keysym: str) -> bool:
        keysym = "Tab" if keysym == SHIFTED_TAB else keysym
        if (keysym.lower() if len(keysym) == 1 else keysym) != self.key:
            return False
        if self.key in _SIGNS.values() or self.key.isdigit():  # whether a sign needs Shift depends on the keyboard
            return held - {"Shift"} == self.held - {"Shift"} and ("Shift" in held or "Shift" not in self.held)
        return held == self.held


def _parse_shortcut(text: str, system: str) -> _Shortcut:
    """The keys of ``Ctrl+Shift+S`` or of the Tk form ``<Control-Shift-s>``."""
    wrong = ValueError(f"shortcut must be keys such as Ctrl+S, F5 or <Control-s>, not {text!r}")
    if not isinstance(text, str) or not text.strip():
        raise wrong
    plain = text.strip()
    if plain.startswith("<") and plain.endswith(">") and len(plain) > 2:
        *names, key = plain[1:-1].split("-")
        names = [name for name in names if name not in ("Key", "KeyPress")]
    elif plain == "+" or plain.endswith("++"):
        names, key = [name for name in plain[:-1].split("+") if name], "+"
    else:
        *names, key = (part.strip() for part in plain.split("+"))
    held = set()
    for name in names:
        modifier = {"mod1": "Command" if system == "aqua" else "Alt"}.get(name.lower()) or _MODIFIERS.get(name.lower())
        if modifier is None or (modifier == "Command" and system != "aqua"):
            raise wrong
        held.add(modifier)
    if not key or any(char.isspace() for char in key) and key.lower() not in _KEYS:
        raise wrong
    keysym = _KEYS.get(key.lower()) or _SIGNS.get(key) or (key.lower() if len(key) == 1 else key.upper() if re.fullmatch(r"[fF]\d+", key) else key)
    return _Shortcut(frozenset(held), keysym)


def _held(event: tk.Event, system: str) -> frozenset[str]:
    """The modifier keys that are down in a key event."""
    # 0x20000 is what Windows reports for Alt, and Tk itself for a key that a program generates.
    masks = {"Shift": 0x1, "Control": 0x4, "Alt": 0x20000 | {"win32": 0, "aqua": 0x10}.get(system, 0x8), "Command": 0x8 if system == "aqua" else 0}
    state = event.state if isinstance(event.state, int) else 0
    return frozenset(name for name, mask in masks.items() if state & mask)


# -- what is in a menu ----------------------------------------------------------------------------------------


@dataclass
class RadioItem(MenuItem):
    """One of several items that share ``variable``. Choosing it stores ``value`` there and then runs ``command``."""

    variable: tk.Variable | None = None
    value: Any = None

    def __post_init__(self) -> None:
        if not isinstance(self.variable, tk.Variable):
            raise ValueError(f"variable must be a tkinter variable, not {self.variable!r}")
        self.checked = True  # gives the item the column with the mark; ``on`` says whether it is shown

    @property
    def on(self) -> bool:
        return str(self.variable.get()) == str(self.value)  # type: ignore[union-attr]


@dataclass
class ActionItem:
    """An ``actions.Action`` as a menu item with an icon. The action gives the text, the shortcut and the states."""

    action: Action
    icon: str = ""
    danger: bool = False

    @property
    def enabled(self) -> bool:
        return self.action.enabled

    @property
    def shortcut(self) -> str:
        return self.action.shortcut


_Entry = MenuItem | ActionItem | None  # None is a separator


def _entries(items: Iterable[Any], nested: bool = False) -> list[_Entry]:
    """Menu entries from ``MenuItem``, ``Action``, ``ActionItem``, a dict, a tuple or "-", all of them checked."""
    if isinstance(items, str) or not isinstance(items, Iterable):
        raise ValueError(f"items must be a list of menu items, not {items!r}")
    found: list[_Entry] = []
    for raw in items:
        if isinstance(raw, Action):
            raw = ActionItem(raw)
        if isinstance(raw, ActionItem):
            if not isinstance(raw.action, Action):
                raise ValueError(f"action must be an Action, not {raw.action!r}")
            navigation.menu_items([MenuItem("", icon=raw.icon)])
            found.append(raw)
            continue
        if isinstance(raw, dict):
            raw = MenuItem(**raw)
        elif isinstance(raw, tuple):
            raw = MenuItem(*raw)
        if isinstance(raw, MenuItem) and raw.items:
            if nested:
                raise ValueError(f"items may be nested one level deep: {raw.text!r} is too deep")
            navigation.menu_items([replace(raw, items=())])
            _entries(raw.items, nested=True)
            found.append(raw)
        else:
            found += navigation.menu_items([raw])
    return found


def _run(entry: MenuItem | ActionItem) -> None:
    """Do what choosing the entry does."""
    if isinstance(entry, ActionItem):
        entry.action.invoke()
        return
    if isinstance(entry, RadioItem):
        entry.variable.set(entry.value)  # type: ignore[union-attr]
    elif isinstance(entry.checked, tk.Variable):
        entry.checked.set(not entry.on)
    if entry.command is not None:
        entry.command()


def _as_shown(entry: _Entry) -> MenuItem | str:
    """The entry as ``PopupMenu`` takes it, in its present state."""
    if entry is None:
        return SEPARATOR
    if isinstance(entry, ActionItem):
        action = entry.action
        return MenuItem(split_caption(action.text)[0], action.invoke, entry.icon, describe_shortcut(action.shortcut),
                        action.checked if action.checkable else None, action.enabled, danger=entry.danger)
    keys = describe_shortcut(entry.shortcut) if entry.shortcut.startswith("<") else entry.shortcut
    if entry.items:
        return replace(entry, shortcut=keys, items=[_as_shown(child) for child in _entries(entry.items, nested=True)])
    if isinstance(entry, RadioItem):
        return replace(entry, shortcut=keys, command=lambda: _run(entry))
    return replace(entry, shortcut=keys)


# -- menu bar -------------------------------------------------------------------------------------------------


class _Drop(PopupMenu):
    """The menu under a title. Left and Right go on to the menus beside it where they have no submenu to open or close."""

    def __init__(self, bar: MenuBar, menu: BarMenu, owner: tk.Misc) -> None:
        super().__init__(owner)
        self.bar, self.menu = bar, menu
        self.on_close = lambda: bar._drop_closed(menu)

    def _closed(self, depth: int) -> None:
        if self.bar._switching and depth == 0:  # the keyboard goes to the next menu, not back to where it was
            self._levels[0][0].had_keyboard = False
        super()._closed(depth)

    def _key(self, event: tk.Event) -> str | None:
        if self._levels:
            panel, key, held = self._levels[-1][1], event.keysym, _held(event, self.bar._system)
            item = panel.items[panel.active] if 0 <= panel.active < len(panel.items) else None
            if key == "F10":
                self.close()
                return "break"
            if "Alt" in held and "Control" not in held:
                self.bar._open_letter(event)
                return "break"
            if key == "Right" and self.menu is self.bar._more and item is not None:
                self._choose(panel, panel.active)
                return "break"
            if key == "Right" and (len(self._levels) > 1 or item is None or not item.items or not item.enabled):
                self.bar._step(1)
                return "break"
            if key == "Left" and len(self._levels) == 1:
                self.bar._step(-1)
                return "break"
        return super()._key(event)


class _Title(ctl.Control):
    """The name of a menu in the bar."""

    def __init__(self, bar: MenuBar, menu: BarMenu, icon: str = "") -> None:
        self.bar, self.menu, self.icon = bar, menu, icon
        self._over = False
        super().__init__(bar)
        super().configure(takefocus=0)  # as in every program, F10 and Alt lead to the menu bar and Tab passes it by
        self.listen("<Enter>", lambda _event: self._set_over(True))
        self.listen("<Leave>", lambda _event: self._set_over(False))
        self.listen("<ButtonPress-1>", lambda _event: self._press())
        self.listen("<B1-Motion>", lambda event: self._drag(event, False))
        self.listen("<ButtonRelease-1>", lambda event: self._drag(event, True))
        for key, action in (("<Left>", lambda: bar._step(-1)), ("<Right>", lambda: bar._step(1)), ("<Escape>", bar.deactivate), ("<Tab>", bar.deactivate),
                            *((key, lambda: bar._open(menu, True)) for key in ("<Down>", "<Up>", "<Return>", "<KP_Enter>", "<space>"))):
            self.listen(key, lambda _event, action=action: action() or "break")
        self.listen("<KeyPress>", lambda event: "break" if not _held(event, bar._system) - {"Shift"} and bar._open_letter(event) else None)
        self.fit()

    @property
    def label(self) -> tuple[str, int | None]:
        return split_caption(self.menu.text)

    def fit(self) -> None:
        wide = self.px(32) if self.icon else self.font().measure(self.label[0]) + 2 * self.px(10)
        super().configure(width=min(wide, self.winfo_screenwidth()), height=self.px(28))
        self.invalidate()

    def _take_focus(self, _event: tk.Event) -> None:
        """A click opens the menu, which takes the keyboard itself."""

    def _set_over(self, over: bool) -> None:
        self._over = over
        self.invalidate()
        if over and self.bar._current not in (None, self.menu):
            self.bar._open(self.menu)

    def _press(self) -> None:
        if self.bar._current is self.menu or self.bar._current is not None and self.menu is self.bar._more and self.bar._current in self.bar._hidden:
            self.bar.close()
        else:
            self.bar._open(self.menu)

    def _drag(self, event: tk.Event, let_go: bool) -> None:
        """The button is held from the title on: Tk sends all of it here, so pass it on to the menu under the pointer."""
        current = self.bar._current
        if current is None:
            return
        under = self.winfo_containing(event.x_root, event.y_root)
        if isinstance(under, _Title) and under.bar is self.bar and under.menu is not current and not let_go:
            self.bar._open(under.menu)
        for _window, panel in list(current._drop._levels):
            if under is panel:
                row = panel.row_at(event.y_root - panel.winfo_rooty())
                current._drop._click(panel, row) if let_go else current._drop._hover(panel, row)

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        text, letter = self.label
        opened = self.bar._current is self.menu or self.menu is self.bar._more and self.bar._current in self.bar._hidden
        ink = self.ink(palette)
        if paint.shape_of(self).band:  # the part of the shaded bar that lies behind this title
            _shade_bar(self, self.bar.winfo_height(), self.winfo_y())
        if self.classic and self.enabled:
            if opened and paint.shape_of(self).name == "beos":  # the title of the open menu has the colours of a chosen entry
                fill, ink = overlay.chosen(self, palette, menu=True)
                self.round_rect(0, 0, width, height, 0, fill=fill)
            elif paint.shape_of(self).name == "win95" and (opened or self._over):  # pressed in while its menu is open, raised under the pointer
                self.round_rect(0, 0, width, height, 0, fill=self.backdrop(), relief="sunken" if opened else "raised")
        elif self.enabled and (opened or self._focused or self._over):
            self.round_rect(0, 0, width, height, self.px(6), fill=look.blend(self, self.backdrop(), palette["text"], 0.13 if opened else 0.07))
        middle, font = height / 2, self.font()
        if self.icon:
            glyph = self.px(16)
            self.stamp(icons.image(self, self.icon, glyph, ink), (width - glyph) / 2, (height - glyph) / 2)
        else:
            left, room = self.px(10), width - 2 * self.px(10)
            shown = ctl.fit_text(font, text, room)
            self.create_text(left, middle, text=shown, anchor="w", font=font, fill=ink)
            if letter is not None and letter < len(shown) and shown[letter] == text[letter]:
                start = left + font.measure(text[:letter])
                line = round(middle - font.metrics("linespace") / 2 + font.metrics("ascent")) + self.px(1)
                self.create_rectangle(start, line, start + font.measure(text[letter]), line + self.px(1), fill=ink, width=0)
        self.ring(0, 0, width, height, palette, self.px(6))


class BarMenu:
    """One menu of a ``MenuBar``. A ``&`` in ``text`` stands before the letter that opens it with Alt (``&&`` is a plain
    &). ``items`` can be read, assigned and added to at any time."""

    def __init__(self, bar: MenuBar, text: str, items: Iterable[Any] = (), enabled: bool = True, icon: str = "") -> None:
        self._bar, self._text, self._enabled = bar, str(text), bool(enabled)
        self._entries: list[_Entry] = []
        self._links: set[int] = set()  # the actions that report a new shortcut
        self._title = _Title(bar, self, icon)
        self._title.set_enabled(self._enabled)
        self._title.configure(takefocus=0)
        self._drop = _Drop(bar, self, self._title)
        try:
            self.items = items  # type: ignore[assignment]
        except ValueError:
            self._title.destroy()
            raise

    @property
    def text(self) -> str:
        return self._text

    @text.setter
    def text(self, text: str) -> None:
        self._text = str(text)
        self._title.fit()
        self._bar._layout_later()

    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, enabled: Any) -> None:
        self._enabled = bool(enabled)
        if not self._enabled:
            self._drop.close()
        self._title.set_enabled(self._enabled)
        self._title.configure(takefocus=0)

    @property
    def items(self) -> list[_Entry]:
        """The entries: ``MenuItem``, ``RadioItem``, ``ActionItem`` or None for a separator. Changing a field of one of
        them shows the next time the menu opens; call ``MenuBar.refresh`` after changing a shortcut."""
        return list(self._entries)

    @items.setter
    def items(self, items: Iterable[Any]) -> None:
        found = _entries(items)
        self._bar._check_shortcuts(found)
        self._drop.close()
        self._entries = found
        self._bar.refresh()

    def add(self, item: Any) -> Any:
        """Append an item and return it: a ``MenuItem``, an ``Action``, or "-" for a line."""
        self.items = [*(SEPARATOR if entry is None else entry for entry in self._entries), item]  # type: ignore[assignment]
        return self._entries[-1]

    def open(self) -> None:
        """Open the menu, as a click on its title does."""
        self._bar._open(self)

    @property
    def is_open(self) -> bool:
        return self._drop.is_open

    def _shown(self) -> list[MenuItem | str]:
        if self is not self._bar._more:
            return [_as_shown(entry) for entry in self._entries]
        return [MenuItem(split_caption(menu.text)[0], lambda menu=menu: self._bar._open(menu, True), enabled=menu.enabled) for menu in self._bar._hidden]


class _ActionLink:
    """Tells the bar that an action changed, for as long as the menu holds the action. See ``Action.link_tool``."""

    def __init__(self, bar: MenuBar, menu: BarMenu, action: Action) -> None:
        self.bar, self.menu, self.action = bar, menu, action
        self.last = action.shortcut

    def set_command(self, _command: Callable[[], Any]) -> None:
        """The menu calls the action itself."""

    def apply_action(self, action: Action) -> None:
        if action.shortcut != self.last:
            self.last = action.shortcut
            self.bar.refresh()

    def alive(self) -> bool:
        return id(self.action) in self.menu._links and look.alive(self.bar)


class MenuBar(tk.Frame):
    """A row of menus. ``add_menu`` returns the new menu. Titles that do not fit are in the menu behind the three dots."""

    HEIGHT = 36

    def __init__(self, master: tk.Misc, **options: Any) -> None:
        super().__init__(master, borderwidth=0, highlightthickness=0, **options)
        self.window = self.winfo_toplevel()
        self._system = _system(self)
        self._menus: list[BarMenu] = []
        self._face: tk.Canvas | None = None  # the shaded face, made when a style asks for one
        self._hidden: list[BarMenu] = []
        self._current: BarMenu | None = None  # the open menu
        self._before: tk.Misc | None = None  # who had the keyboard before the bar
        self._switching = self._queued = self._alt_alone = False
        self._bound: set[str] = set()
        self._heard: list[tuple[str, str, str]] = []  # tag, event and Tcl command of every key binding
        self._keys_tag, self._alt_tag = f"TkRadMenuKeys{id(self)}", f"TkRadMenuAlt{id(self)}"
        self._more = BarMenu(self, "More", icon="more")
        Tooltip(self._more._title, lambda: "" if self._current is not None else "More menus")
        super().configure(height=look.px(self, self.HEIGHT))
        self._hear_keys()
        self.bind("<Configure>", lambda _event: self._layout_later(), add="+")
        self.bind("<Configure>", lambda _event: self._redraw_titles(), add="+")
        self.bind("<Destroy>", self._gone, add="+")
        look.follow(self, self.restyle)
        self.restyle()

    # -- the menus ----------------------------------------------------------------------------------------

    @property
    def menus(self) -> list[BarMenu]:
        return list(self._menus)

    @property
    def hidden(self) -> list[BarMenu]:
        """The menus whose titles do not fit now."""
        return list(self._hidden)

    def add_menu(self, text: str, items: Iterable[Any] = (), enabled: bool = True) -> BarMenu:
        """Append a menu, such as ``add_menu("&File", [MenuItem("Open", open_file, shortcut="Ctrl+O"), "-", quit_action])``."""
        if not str(text).strip():
            raise ValueError(f"text must name the menu, not {text!r}")
        menu = BarMenu(self, text, items, enabled)
        self._menus.append(menu)
        self.refresh()
        self._layout_later()
        return menu

    def remove_menu(self, menu: BarMenu) -> None:
        if menu not in self._menus:
            raise ValueError(f"menu must be one of this bar, not {menu!r}")
        menu._drop.close()
        self._menus.remove(menu)
        menu._links.clear()
        menu._title.destroy()
        self._layout_later()

    def _walk(self, menus: Iterable[BarMenu], only_enabled: bool = False) -> Iterator[tuple[BarMenu, MenuItem | ActionItem]]:
        """Every entry that is not a line, with those of the submenus."""
        for menu in menus:
            if only_enabled and not menu.enabled:
                continue
            for entry in menu._entries:
                if entry is None or only_enabled and not entry.enabled:
                    continue
                yield menu, entry
                if isinstance(entry, MenuItem) and entry.items:
                    for child in _entries(entry.items, nested=True):
                        if child is not None and (child.enabled or not only_enabled):
                            yield menu, child

    # -- shortcuts ------------------------------------------------------------------------------------------

    def _check_shortcuts(self, entries: list[_Entry]) -> None:
        for entry in entries:
            for one in (entry, *(_entries(entry.items, nested=True) if isinstance(entry, MenuItem) else ())):
                if one is not None and one.shortcut:
                    self._sequences(one.shortcut)

    def _sequences(self, text: str) -> list[str]:
        """The Tk events of a shortcut; Tk has the last word on the name of a key."""
        found = _parse_shortcut(text, self._system).sequences()
        if self._system == "x11":
            found += [sequence.replace("Key-Tab>", f"Key-{SHIFTED_TAB}>") for sequence in found if sequence.endswith("Key-Tab>")]
        try:
            for sequence in found:
                self.tk.call("bind", f"{self._keys_tag}Probe", sequence, "#")
                self.tk.call("bind", f"{self._keys_tag}Probe", sequence, "")
        except tk.TclError:
            raise ValueError(f"shortcut must be keys such as Ctrl+S, F5 or <Control-s>, not {text!r}") from None
        return found

    def refresh(self) -> None:
        """Bind the shortcuts again, after the program changed the ``shortcut`` of an item."""
        links: dict[int, set[int]] = {}
        for menu, entry in self._walk(self._menus):
            for sequence in self._sequences(entry.shortcut) if entry.shortcut else ():
                if sequence not in self._bound:
                    self._bound.add(sequence)
                    self._hear(self._keys_tag, sequence, self._key_pressed)
            if isinstance(entry, ActionItem):
                links.setdefault(id(menu), set()).add(id(entry.action))
                if id(entry.action) not in menu._links:
                    menu._links.add(id(entry.action))
                    entry.action.link_tool(_ActionLink(self, menu, entry.action))
        for menu in self._menus:
            menu._links &= links.get(id(menu), set())

    def _hear(self, tag: str, sequence: str, handler: Callable[[tk.Event], Any]) -> None:
        self._heard.append((tag, sequence, self.bind_class(tag, sequence, handler)))

    def _hear_keys(self) -> None:
        """Two binding tags on whatever widget has the keyboard. The first only notes whether Alt was pressed alone, also when
        the widget keeps the key to itself. The second runs shortcuts before the class of the widget sees the key."""
        self._hear(self._keys_tag, "<F10>", self._key_pressed)
        self._hear(self._alt_tag, "<KeyPress>", self._note_key)
        if self._system != "aqua":  # there Option types letters
            self._hear(self._keys_tag, "<Alt-KeyPress>", self._key_pressed)
            self._hear(self._alt_tag, "<FocusOut>", lambda _event: self._forget_alt())
            self._hear(self._alt_tag, "<ButtonPress>", lambda _event: self._forget_alt())
            for key in _ALT_KEYS:
                self._hear(self._alt_tag, f"<KeyRelease-{key}>", self._alt_released)
        self._window_bindings = [("<FocusIn>", self.window.bind("<FocusIn>", lambda event: self._claim(event.widget), add="+")),
                                 ("<ButtonPress>", self.window.bind("<ButtonPress>", lambda _event: self._forget_alt(), add="+"))]
        self._claim(_focused(self.window))

    def _claim(self, widget: Any) -> None:
        # A floating dock panel is a window of its own, and its widgets keep the main window among their tags.
        if not isinstance(widget, tk.Misc) or str(self.window) not in widget.bindtags():
            return
        tags = [tag for tag in widget.bindtags() if tag not in (self._keys_tag, self._alt_tag)]
        kind = widget.winfo_class()
        place = tags.index(kind) if kind in tags else min(1, len(tags))
        wanted = (self._alt_tag, *tags[:place], self._keys_tag, *tags[place:])
        if wanted != widget.bindtags():
            widget.bindtags(wanted)

    def _forget_alt(self) -> None:
        self._alt_alone = False

    def _note_key(self, event: tk.Event) -> str | None:
        if self._current is not None:  # a fast typist is ahead of the desktop, which has yet to give the menu the keyboard
            return self._current._drop._key(event)
        self._alt_alone = event.keysym in _ALT_KEYS and not _held(event, self._system) - {"Alt"}
        return None

    def _alt_released(self, _event: tk.Event) -> str | None:
        alone, self._alt_alone = self._alt_alone, False
        if not alone or self._blocked():
            return None
        self._toggle_active()
        return "break"

    def _blocked(self) -> bool:
        """Whether a dialog holds the input of the application."""
        holder = str(self.tk.call("grab", "current", self.window))
        return bool(holder) and str(self.tk.call("winfo", "toplevel", holder)) != str(self.window)

    def _key_pressed(self, event: tk.Event) -> str | None:
        if self._blocked():
            return None
        held = _held(event, self._system)
        typing = isinstance(event.widget, tk.Misc) and event.widget.winfo_class() in _TYPING_CLASSES
        for _menu, entry in self._walk(self._menus, only_enabled=True):
            if not entry.shortcut or isinstance(entry, MenuItem) and entry.items:
                continue
            keys = _parse_shortcut(entry.shortcut, self._system)
            if keys.fits(held, event.keysym) and not (typing and keys.types):
                try:
                    _run(entry)
                except Exception:  # reported as Tk does it, but the widget must not get the key as well
                    self._root().report_callback_exception(*sys.exc_info())
                return "break"
        if event.keysym == "F10" and not held:
            self._toggle_active()
            return "break"
        return "break" if held - {"Shift"} == {"Alt"} and self._open_letter(event) else None

    def _open_letter(self, event: tk.Event) -> bool:
        """Open the menu whose underlined letter was pressed."""
        wanted = (event.keysym if len(event.keysym) == 1 else event.char or "").casefold()
        for menu in self._menus if wanted else ():
            text, letter = split_caption(menu.text)
            if menu.enabled and letter is not None and text[letter].casefold() == wanted:
                self._open(menu, True)
                return True
        return False

    # -- opening and moving ----------------------------------------------------------------------------------

    @property
    def active(self) -> bool:
        """Whether the bar has the keyboard or one of its menus is open."""
        return self._current is not None or isinstance(_focused(self), _Title) and _focused(self).master is self  # type: ignore[union-attr]

    def _toggle_active(self) -> None:
        self.deactivate() if self.active else self.activate()

    def activate(self) -> None:
        """Give the keyboard to the first title, as F10 does."""
        stops = self._stops()
        if stops and not self.active:
            self._before = _focused(self)
            stops[0]._title.focus_set()

    def deactivate(self) -> None:
        """Close the open menu and give the keyboard back."""
        if self._current is not None:
            self.close()
        elif self.active:
            before, self._before = self._before, None
            navigation._give_back(before, self.window)

    def close(self) -> None:
        """Close the open menu."""
        if self._current is not None:
            self._current._drop.close()

    def _stops(self) -> list[BarMenu]:
        """The titles the arrow keys go through."""
        shown = [menu for menu in self._menus if menu.enabled and menu not in self._hidden]
        return [*shown, self._more] if self._hidden else shown

    def _step(self, step: int) -> None:
        stops, opened = self._stops(), self._current is not None
        if not stops:
            return
        now = self._current or next((menu for menu in stops if menu._title is _focused(self)), stops[0])
        if now in self._hidden and step < 0:
            following = self._more
        else:
            now = self._more if now in self._hidden else now
            following = stops[(stops.index(now) + step) % len(stops)] if now in stops else stops[0]
        if opened:
            self._open(following, True)
        else:
            following._title.focus_set()

    def _open(self, menu: BarMenu, first: bool = False) -> None:
        """Open a menu in place of the one that is open; ``first`` lights its first item, for the keyboard."""
        old = self._current
        if menu is old or not menu.enabled:
            return
        before = self._before if self.active else _focused(self)
        self._flush_layout()
        drop, owner = menu._drop, self._more._title if menu in self._hidden else menu._title
        items = menu._shown()
        self._switching = True
        try:
            # The new menu opens first: the keyboard then goes from menu to menu and never through the widget that had it,
            # which might check its value or show a list each time. Two menus under one title have to take turns.
            if old is not None and old._drop.owner is owner:
                old._drop.close()
            drop.owner = owner
            drop.items = items
            drop.open()
            if old is not None:
                old._drop.close()
        finally:
            self._switching = False
        self._before = before
        if drop.is_open:
            self._current, drop._before = menu, before
            if first:
                drop.move(1)
        else:  # nothing in it: the title stands in for the menu, so that the arrow keys go on
            self._current = None
            owner.focus_force()
        self._redraw_titles()

    def _drop_closed(self, menu: BarMenu) -> None:
        if self._current is menu and not self._switching:
            self._current = self._before = None
            self._redraw_titles()

    def _redraw_titles(self) -> None:
        for menu in (*self._menus, self._more):
            if look.alive(menu._title):
                menu._title.invalidate()

    # -- layout and looks --------------------------------------------------------------------------------------

    def _layout_later(self) -> None:
        if not self._queued:
            self._queued = True
            look.later(self, self._flush_layout)

    def _flush_layout(self) -> None:
        if self._queued:
            self._queued = False
            self._layout()

    def _layout(self) -> None:
        side, gap, room = look.px(self, 6), look.px(self, 2), self.winfo_width()
        wide = [menu._title.winfo_reqwidth() + gap for menu in self._menus]
        wanted = sum(wide) + 2 * side
        if int(super().cget("width")) != wanted:
            super().configure(width=wanted)
        count = len(wide)
        if 1 < room < wanted:
            left = room - 2 * side - self._more._title.winfo_reqwidth()
            count = 0
            while count < len(wide) and wide[count] <= left:
                left -= wide[count]
                count += 1
        self._hidden = self._menus[count:]
        x = side
        for index, menu in enumerate(self._menus):
            if index < count:
                menu._title.place(x=x, rely=0.5, anchor="w")
                x += wide[index]
            else:
                menu._title.place_forget()
        if self._hidden:
            self._more._title.place(x=x, rely=0.5, anchor="w")
        else:
            self._more._drop.close()
            self._more._title.place_forget()

    def restyle(self) -> None:
        super().configure(background=_bar_colour(self))
        self._draw_ground()
        self._redraw_titles()

    def _draw_ground(self) -> None:
        """The shaded face of the bar behind its titles, in a style that has one."""
        shaded = bool(paint.shape_of(self).band)
        if shaded and self._face is None:
            self._face = tk.Canvas(self, highlightthickness=0, borderwidth=0, takefocus=0)
            self._face.bind("<Configure>", lambda _event: self._draw_ground())  # it has its new width later than the bar
        if self._face is None:
            return
        if not shaded:
            self._face.place_forget()
            return
        self._face.bindtags((str(self._face), *self.bindtags()))  # what a program binds to the bar is heard here too
        self._face.place(x=0, y=0, relwidth=1, relheight=1)
        tk.Misc.lower(self._face)
        self._face.configure(background=_bar_colour(self))
        self._face.delete("all")
        _shade_bar(self._face, self.winfo_height(), 0)

    def _gone(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        for sequence, name in self._window_bindings:
            look.unbind(self.window, sequence, name)
        for tag, sequence, _name in self._heard:
            self.unbind_class(tag, sequence)
        look.drop_commands(self, [name for _tag, _sequence, name in self._heard])  # they belong to the root and hold the bar


def _shade_bar(canvas: tk.Canvas, height: int, top: int) -> None:
    """Draw the face of a menu bar of this height on ``canvas``, which begins ``top`` pixels below the top of the bar."""
    grey = look.colours(canvas)["window"]
    picture = paint.box(canvas, canvas.winfo_width() + 8, max(2, height), fill=grey, relief="band")
    canvas.create_image(-4, -top, image=picture, anchor="nw")
    canvas.__dict__["_shade"] = picture  # Tk does not keep it


def _bar_colour(bar: tk.Misc) -> str:
    """The background of a menu bar or a status bar: what it stands on, or the grey of the window in a classic style,
    where a bar is flat grey wherever it is."""
    return look.colours(bar)["window"] if overlay.classic(bar) else look.behind(bar)


# -- status bar -------------------------------------------------------------------------------------------------


def _panel_width(width: Any) -> int | str:
    if width in PANEL_WIDTHS and isinstance(width, str):
        return width
    if isinstance(width, bool) or not isinstance(width, int) or width < 1:
        raise ValueError(f"width must be a number of pixels, {' or '.join(map(repr, PANEL_WIDTHS))}, not {width!r}")
    return width


class StatusPanel(ctl.Control):
    """A text in a ``StatusBar``, with an icon before it. One with a ``command`` works as a button."""

    def __init__(self, bar: StatusBar, text: str = "", width: int | str = "text", icon: str = "", command: Callable[[], Any] | None = None,
                 tooltip: str = "", state: str = "normal") -> None:
        navigation._check_icon(icon)
        self.bar, self.wide = bar, _panel_width(width)
        self._text, self._icon, self._command, self.tooltip = self._line(text), icon, command, str(tooltip)
        self._message: str | None = None
        self._over = self._down = self._cut = False
        super().__init__(bar, state=state, height=look.px(bar, 22))
        self.listen("<Enter>", lambda _event: self._set(over=True))
        self.listen("<Leave>", lambda _event: self._set(over=False))
        self.listen("<ButtonPress-1>", lambda _event: self._set(down=True))
        self.listen("<ButtonRelease-1>", self._released)
        for key in ("<space>", "<Return>", "<KP_Enter>"):
            self.listen(key, lambda _event: self.invoke() or "break")
        for key, step in (("<Left>", -1), ("<Right>", 1), ("<Home>", -9999), ("<End>", 9999)):
            self.listen(key, lambda _event, step=step: bar._step(self, step))
        self.listen("<FocusIn>", lambda _event: bar._stop_at(self))
        Tooltip(self, lambda: self.tooltip or (self.shown if self._cut else ""))
        self._fit()

    @staticmethod
    def _line(text: Any) -> str:
        return " ".join(str("" if text is None else text).splitlines())

    @property
    def text(self) -> str:
        """The text of the panel. A passing message covers it and does not change it."""
        return self._text

    @text.setter
    def text(self, text: Any) -> None:
        line = self._line(text)
        if line != self._text:
            self._text = line
            self._fit()

    @property
    def icon(self) -> str:
        return self._icon

    @icon.setter
    def icon(self, icon: str) -> None:
        navigation._check_icon(icon)
        self._icon = icon
        self._fit()

    @property
    def command(self) -> Callable[[], Any] | None:
        return self._command

    @command.setter
    def command(self, command: Callable[[], Any] | None) -> None:
        self._command = command
        self.bar._layout_later()
        self.invalidate()

    @property
    def shown(self) -> str:
        """The text as the user sees it now, before it is cut to fit."""
        return self._text if self._message is None else self._message

    @property
    def clickable(self) -> bool:
        return self._command is not None and self.enabled

    def invoke(self) -> None:
        """Run the command, as a click does."""
        if self.clickable:
            self._command()  # type: ignore[misc]

    def _cover(self, message: str | None) -> None:
        self._message = None if message is None else self._line(message)
        self._fit()

    def _fit(self) -> None:
        if self.wide == "text":
            text = self.font(0.94).measure(self.shown)
            wide = text + 2 * self.px(8) + (self.px(14) + (self.px(6) if text else 0) if self._icon else 0)
        else:
            wide = self.px(48 if self.wide == "stretch" else self.wide)  # type: ignore[arg-type]
        wide = min(wide, self.winfo_screenwidth())
        if wide != int(self.cget("width")):
            super().configure(width=wide)
            self.bar._layout_later()
        self.invalidate()

    def _take_focus(self, _event: tk.Event) -> None:
        """A click leaves the keyboard where it is."""

    def _apply_enabled(self) -> None:
        self._down = False
        self.bar._layout_later()

    def _set(self, over: bool | None = None, down: bool | None = None) -> None:
        self._over = self._over if over is None else over
        self._down = (self._down if down is None else down) and self.clickable
        super().configure(cursor="hand2" if self._over and self.clickable else "")
        if self._command is not None:
            self.invalidate()

    def _released(self, event: tk.Event) -> None:
        pressed = self._down and 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height()
        self._set(down=False)
        if pressed:
            self.invoke()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        if self.classic:  # a panel of a status bar lies in; one that can be clicked goes down while it is held
            self.round_rect(0, 0, width, height, 0, fill=self.backdrop(), relief="pressed" if self.clickable and self._down else "sunken")
        elif self.clickable and (self._over or self._down):
            fill = look.blend(self, self.backdrop(), palette["text"], 0.14 if self._down else 0.07)
            self.round_rect(0, 0, width, height, self.px(6), fill=fill)
        ink = self.ink(palette, "text" if self.classic or self._message is not None or self.clickable and self._over else "text_muted")
        left, middle, font, glyph = self.px(8), height / 2, self.font(0.94), self.px(14)
        if self._icon:
            self.stamp(icons.image(self, self._icon, glyph, ink), left, (height - glyph) / 2)
            left += glyph + self.px(6)
        shown = ctl.fit_text(font, self.shown, width - left - self.px(8) + 1)
        self._cut = shown != self.shown
        self.create_text(left, middle, text=shown, anchor="w", font=font, fill=ink)
        if self.clickable:
            self.ring(0, 0, width, height, palette, self.px(6))


class _Grip(ctl.Control):
    """The corner that resizes the window."""

    focusable = False

    def __init__(self, bar: StatusBar) -> None:
        self._start: tuple[int, int, int, int] | None = None
        super().__init__(bar, width=look.px(bar, 16), height=look.px(bar, 16), cursor="bottom_right_corner")
        self.listen("<ButtonPress-1>", self._press)
        self.listen("<B1-Motion>", self._drag)
        self.listen("<ButtonRelease-1>", lambda _event: self._press(None))

    def _take_focus(self, _event: tk.Event) -> None:
        """The keyboard stays where it is."""

    @property
    def wanted(self) -> bool:
        """Whether the window can be resized by a corner now."""
        window = self.winfo_toplevel()
        return all(window.resizable()) and not _is_maximised(window) and not _is_full(window)

    def _press(self, event: tk.Event | None) -> None:
        window = self.winfo_toplevel()
        self._start = None if event is None else (event.x_root, event.y_root, window.winfo_width(), window.winfo_height())

    def _drag(self, event: tk.Event) -> None:
        if self._start is None:
            return
        window, (x, y, wide, high) = self.winfo_toplevel(), self._start
        (low_w, low_h), (most_w, most_h) = window.minsize(), window.maxsize()
        window.geometry(f"{max(low_w, 1, min(most_w, wide + event.x_root - x))}x{max(low_h, 1, min(most_h, high + event.y_root - y))}")

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        colour, dot, gap = look.blend(self, self.backdrop(), palette["text_muted"], 0.7), self.px(2), self.px(4)
        for row in range(3):
            for column in range(3 - row):
                right, bottom = width - self.px(3) - column * gap, height - self.px(3) - row * gap
                self.create_rectangle(right - dot, bottom - dot, right, bottom, fill=colour, width=0)


def _is_maximised(window: Any) -> bool:
    try:
        return window.state() == "zoomed" or bool(window.attributes("-zoomed"))
    except tk.TclError:  # only X11 has the attribute
        return False


def _is_full(window: Any) -> bool:
    try:
        return bool(window.attributes("-fullscreen"))
    except tk.TclError:
        return False


class StatusBar(tk.Frame):
    """A row of panels at the bottom of a window. A panel is a number of design pixels wide, as wide as its ``"text"``,
    or takes the room that is left (``"stretch"``). When there is too little room the last panels are left out first."""

    HEIGHT = 28

    def __init__(self, master: tk.Misc, grip: bool = False, **options: Any) -> None:
        super().__init__(master, borderwidth=0, highlightthickness=0, **options)
        self._parts: list[tuple[tk.Widget, int | str]] = []
        self._lines: list[tk.Frame] = []
        self._queued = False
        self._stop: StatusPanel | None = None  # the panel that Tab reaches
        self._told: StatusPanel | None = None  # the panel that shows the message
        self._job: str | None = None
        self.hidden: list[tk.Widget] = []
        self._edge = tk.Frame(self, borderwidth=0)
        self._edge.place(x=0, y=0, relwidth=1, height=look.px(self, 1))
        self._grip = _Grip(self) if grip else None
        super().configure(height=look.px(self, self.HEIGHT))
        self.bind("<Configure>", lambda _event: self._layout_later(), add="+")
        look.follow(self, self.restyle)
        self.restyle()

    # -- the panels ---------------------------------------------------------------------------------------------

    @property
    def panels(self) -> list[StatusPanel]:
        return [part for part, _width in self._parts if isinstance(part, StatusPanel)]

    def add_panel(self, text: str = "", width: int | str = "text", icon: str = "", command: Callable[[], Any] | None = None,
                  tooltip: str = "", state: str = "normal") -> StatusPanel:
        """Append a panel. Assign its ``text`` and ``icon`` later on. A text that is cut shows in full as a tooltip."""
        panel = StatusPanel(self, text, width, icon, command, tooltip, state)
        self._add(panel, panel.wide)
        return panel

    def add_widget(self, widget: tk.Widget, width: int | str = "text") -> tk.Widget:
        """Append a widget of your own, made with the status bar as its master. ``"text"`` is the width it asks for."""
        if not isinstance(widget, tk.Widget) or widget.master is not self:
            raise ValueError(f"widget must be created with the status bar as its master, not {widget!r}")
        self._add(widget, _panel_width(width))
        return widget

    def _add(self, widget: tk.Widget, width: int | str) -> None:
        self._parts.append((widget, width))
        widget.bind("<Destroy>", lambda event: self._forget(widget) if event.widget is widget else None, add="+")
        self._layout_later()

    def _forget(self, widget: tk.Widget) -> None:
        self._parts = [part for part in self._parts if part[0] is not widget]
        if self._stop is widget:
            self._stop = None
        if self._told is widget:
            self._told = None
        if look.alive(self):
            self._layout_later()

    # -- passing messages ------------------------------------------------------------------------------------------

    def _teller(self) -> StatusPanel | None:
        panels = self.panels
        return next((panel for panel in panels if panel.wide == "stretch"), panels[0] if panels else None)

    def show_message(self, text: str, timeout_ms: int = MESSAGE_MS) -> None:
        """Show a text over the first stretching panel (else the first one) and take it away after ``timeout_ms``
        milliseconds; 0 leaves it until ``clear_message``. The panel's own text may change in the meantime."""
        ctl.whole(timeout_ms, "timeout_ms", 0)
        teller = self._teller() or self.add_panel(width="stretch")
        if self._told is not teller:
            self.clear_message()
        self._cancel()
        self._told = teller
        teller._cover(str(text))
        if timeout_ms:
            self._job = look.later(self, self.clear_message, timeout_ms)

    def clear_message(self) -> None:
        """Take the passing message away now."""
        self._cancel()
        told, self._told = self._told, None
        if told is not None:
            told._cover(None)

    def _cancel(self) -> None:
        if self._job is not None:
            look.cancel_later(self, self._job)
            self._job = None

    # -- layout and looks -------------------------------------------------------------------------------------------

    def _layout_later(self) -> None:
        if not self._queued:
            self._queued = True
            look.later(self, self._layout)

    def _layout(self) -> None:
        self._queued = False
        side, gap = look.px(self, 6), look.px(self, 9)
        room = self.winfo_width() - 2 * side
        if self._grip is not None and self._grip.wanted:
            self._grip.place(relx=1, rely=1, anchor="se")
            room -= self._grip.winfo_reqwidth()
        elif self._grip is not None:
            self._grip.place_forget()

        def wide(part: tuple[tk.Widget, int | str]) -> int:
            widget, width = part
            if width == "stretch":
                return look.px(self, 48)
            return look.px(self, width) if isinstance(width, int) else widget.winfo_reqwidth()

        def total() -> int:
            return sum(wide(part) for part in shown) + gap * max(0, len(shown) - 1)

        shown, teller = list(self._parts), self._teller()
        wanted = total() + 2 * side
        if int(super().cget("width")) != wanted:
            super().configure(width=wanted)
        while self.winfo_width() > 1 and len(shown) > 1 and total() > room:
            shown.remove(next(part for part in reversed(shown) if part[0] is not teller))
        self.hidden = [part[0] for part in self._parts if part not in shown]
        stretching = sum(1 for part in shown if part[1] == "stretch")
        spare = max(0, room - total())
        while len(self._lines) < len(shown) - 1:
            self._lines.append(tk.Frame(self, borderwidth=0, background=self._line_colour()))
        for line in self._lines:
            line.place_forget()
        for widget in self.hidden:
            widget.place_forget()
        x = side
        for index, part in enumerate(shown):
            width = wide(part)
            if part[1] == "stretch":
                share = spare // stretching
                width, spare, stretching = width + share, spare - share, stretching - 1
            width = max(1, min(width, side + room - x))
            if index:
                self._lines[index - 1].place(x=x - gap // 2 - 1, rely=0.5, anchor="w", width=look.px(self, 1), height=look.px(self, 14))
            part[0].place(x=x, rely=0.5, anchor="w", width=width)
            x += width + gap
        self._rove()

    def _reachable(self) -> list[StatusPanel]:
        return [panel for panel in self.panels if panel.clickable and panel not in self.hidden]

    def _rove(self) -> None:
        """Give one panel that can be pressed the Tab stop of the bar."""
        able = self._reachable()
        if self._stop not in able:
            self._stop = able[0] if able else None
        for panel in self.panels:
            tk.Canvas.configure(panel, takefocus=1 if panel is self._stop else 0)

    def _stop_at(self, panel: StatusPanel) -> None:
        self._stop = panel
        self._rove()

    def _step(self, panel: StatusPanel, step: int) -> str:
        able = self._reachable()
        if panel in able:
            able[max(0, min(able.index(panel) + step, len(able) - 1))].focus_set()
        return "break"

    def _line_colour(self) -> str:
        """The colour of the lines between the panels; sunken panels need none."""
        return _bar_colour(self) if overlay.classic(self) else look.colours(self)["border"]

    def restyle(self) -> None:
        super().configure(background=_bar_colour(self))
        for line in (self._edge, *self._lines):
            line.configure(background=self._line_colour())
        for widget in (*(part[0] for part in self._parts), *([self._grip] if self._grip is not None else [])):
            if callable(getattr(widget, "invalidate", None)):
                widget.invalidate()  # type: ignore[union-attr]


# -- the window ----------------------------------------------------------------------------------------------------


def _size(value: Any, name: str) -> tuple[int, int]:
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        raise ValueError(f"{name} must be a width and a height, not {value!r}")
    return ctl.whole(value[0], name, 1), ctl.whole(value[1], name, 1)


class AppWindow:
    """Builds a main window in a ``Tk`` or ``Toplevel``: menu bar, toolbars, ``body`` and status bar from top to bottom.

    ``menu_bar``, ``toolbar`` and ``status_bar`` are made when they are first used, so a window without one has no gap
    there. Put your widgets in ``body``. ``size`` and ``min_size`` are design pixels. ``settings`` is a ``Settings`` of the
    same window; with its ``remember_window`` the window comes back where it was, and ``size`` counts only the first time.
    ``on_close`` is called before the window closes and keeps it open by returning False. F11 fills the screen."""

    def __init__(self, window: tk.Tk | tk.Toplevel, title: str = "", settings: Settings | None = None, size: tuple[int, int] = (960, 640),
                 min_size: tuple[int, int] = (480, 320), on_close: Callable[[], Any] | None = None) -> None:
        if not isinstance(window, (tk.Tk, tk.Toplevel)):
            raise ValueError(f"window must be a Tk or a Toplevel, not {window!r}")
        if settings is not None and (not isinstance(settings, Settings) or settings.window is not window):
            raise ValueError(f"settings must be the Settings of this window, not {settings!r}")
        wide, high = _size(size, "size")
        low_w, low_h = _size(min_size, "min_size")
        self.window, self.settings, self.on_close = window, settings, on_close
        self._title, self._modified = str(title) or window.title(), False
        self._asking = False
        self._wanted_full: bool | None = None  # asked for, and not yet done by the window manager
        self._menu_bar: MenuBar | None = None
        self._toolbar: Toolbar | None = None
        self._status_bar: StatusBar | None = None

        self._shell = ttk.Frame(window)
        self._shell.pack(fill="both", expand=True)
        self._shell.columnconfigure(0, weight=1)
        self._shell.rowconfigure(3, weight=1)
        self.toolbar_area = ttk.Frame(self._shell)
        self._rule = tk.Frame(self._shell, borderwidth=0, height=look.px(window, 1))
        self.body = ttk.Frame(self._shell)
        self.body.grid(row=3, column=0, sticky="nsew")
        self.body.pack_propagate(False)  # the window has the size the user gave it, whatever is put in
        self.body.grid_propagate(False)

        screen = window.winfo_screenwidth(), window.winfo_screenheight()
        low_w, low_h = min(look.px(window, low_w), screen[0]), min(look.px(window, low_h), screen[1])
        window.minsize(low_w, low_h)
        if settings is None or not settings.remember_window or not settings.restore_window():
            wide, high = (max(low, min(look.px(window, value), most)) for value, low, most in zip((wide, high), (low_w, low_h), screen))
            window.geometry(f"{wide}x{high}+{(screen[0] - wide) // 2}+{(screen[1] - high) // 2}")
        self._place = dict(settings._window_state) if settings is not None else {}
        window.bind("<Configure>", self._configured, add="+")
        window.bind("<F11>", self._f11, add="+")
        window.protocol("WM_DELETE_WINDOW", self.close)
        self._show_title()
        look.follow(self._shell, self._restyle)
        self._restyle()

    # -- the parts -----------------------------------------------------------------------------------------------

    @property
    def menu_bar(self) -> MenuBar:
        if self._menu_bar is None:
            self._menu_bar = MenuBar(self._shell)
            self._menu_bar.grid(row=0, column=0, sticky="ew")
            self._rule.grid(row=2, column=0, sticky="ew")
        return self._menu_bar

    @property
    def toolbar(self) -> Toolbar:
        """The first toolbar. Pack more of them, or another widget, into ``toolbar_area``."""
        if self._toolbar is None:
            self._toolbar = Toolbar(self.toolbar_area)
            self._toolbar.pack(side="top", fill="x")
            self.toolbar_area.grid(row=1, column=0, sticky="ew")
            self._rule.grid(row=2, column=0, sticky="ew")
        return self._toolbar

    @property
    def status_bar(self) -> StatusBar:
        if self._status_bar is None:
            self._status_bar = StatusBar(self._shell, grip=True)
            self._status_bar.grid(row=4, column=0, sticky="ew")
        return self._status_bar

    def _restyle(self) -> None:
        self._rule.configure(background=look.colours(self._shell)["border"])

    # -- the title ------------------------------------------------------------------------------------------------

    @property
    def title(self) -> str:
        """The title without the mark of a modified document."""
        return self._title

    @title.setter
    def title(self, title: str) -> None:
        self._title = str(title)
        self._show_title()

    @property
    def modified(self) -> bool:
        """Whether there is unsaved work; the title then starts with an asterisk."""
        return self._modified

    @modified.setter
    def modified(self, modified: Any) -> None:
        self._modified = bool(modified)
        self._show_title()

    def _show_title(self) -> None:
        self.window.title((MODIFIED_MARK if self._modified else "") + self._title)
        if _system(self.window) == "aqua":
            self.window.attributes("-modified", self._modified)

    # -- full screen and the remembered place ------------------------------------------------------------------------

    @property
    def full_screen(self) -> bool:
        """Whether the window fills the screen, also when the user did that with a key of the desktop."""
        full = _is_full(self.window)
        if self._wanted_full in (None, full):
            self._wanted_full = None
            return full
        return self._wanted_full  # type: ignore[return-value]

    @full_screen.setter
    def full_screen(self, full: Any) -> None:
        full = bool(full)
        if full == self.full_screen:
            return
        self._wanted_full = full
        self.window.attributes("-fullscreen", full)

    def toggle_full_screen(self) -> None:
        self.full_screen = not self.full_screen

    def _f11(self, _event: tk.Event) -> str:
        self.toggle_full_screen()
        return "break"

    def _configured(self, event: tk.Event) -> None:
        """``Settings`` has noted the new place before this runs. The size of a full screen is not one to come back to."""
        if event.widget is not self.window:
            return
        full = self.full_screen  # asked at every change of size, so that a wish the window manager met is not kept
        if self.settings is None:
            return
        if full or _is_full(self.window):
            self.settings._window_state = dict(self._place)
        else:
            self._place = dict(self.settings._window_state)

    # -- closing ---------------------------------------------------------------------------------------------------------

    def close(self) -> bool:
        """Close the window unless ``on_close`` returns False. Tells whether it closed. A second request while ``on_close``
        still asks the user is ignored."""
        if self._asking or not look.alive(self.window):
            return False
        if self.on_close is not None:
            self._asking = True
            try:
                if self.on_close() is False:
                    return False
            finally:
                self._asking = False
        if look.alive(self.window):  # on_close may have closed it itself
            self.window.destroy()
        return True


# -- splash screen --------------------------------------------------------------------------------------------------------


class _SplashBar(ProgressBar):
    def jump(self, fraction: float) -> None:
        """Show a value at once. Between two steps of a start no timer runs that could let the bar glide there."""
        self.indeterminate = False
        self.value = fraction * self.maximum
        self._ticker.stop()
        self._shown = self._from = fraction
        self.redraw()


class _SplashPanel(ctl.Control):
    """The picture, the title and the status line."""

    focusable = False

    def __init__(self, window: tk.Misc, title: str, text: str, picture: tk.PhotoImage | None, wide: int) -> None:
        self.title, self.text, self.picture = title, text, picture
        super().__init__(window)
        high = self.px(28) + (picture.height() + self.px(18) if picture is not None else self.px(8))
        self.title_y = high
        high += self.font(1.6, "bold").metrics("linespace") + self.px(24)
        self.bar_y = high
        high += self.px(6) + self.px(10)
        self.text_y = high
        self.configure(width=self.px(wide), height=high + self.font().metrics("linespace") + self.px(20))

    def backdrop(self) -> str:
        return overlay.panel(self, look.colours(self, self._override))

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        line, side = self.px(1), self.px(28)
        if self.classic:  # a raised grey panel, as every window of the desktop
            self.round_rect(0, 0, width, height, 0, fill=self.backdrop(), relief="raised")
        for box in ((0, 0, width, line), (0, height - line, width, height), (0, 0, line, height), (width - line, 0, width, height)):
            if not self.classic:
                self.create_rectangle(*box, fill=palette["border"], width=0)
        if self.picture is not None:
            self.create_image(width // 2, self.px(28), image=self.picture, anchor="n")
        middle, font = self.picture is not None, self.font(1.6, "bold")
        self.create_text(width / 2 if middle else side, self.title_y, text=ctl.fit_text(font, self.title, width - 2 * side),
                         anchor="n" if middle else "nw", font=font, fill=palette["text"])
        self.create_text(side, self.text_y, text=ctl.fit_text(self.font(), self.text, width - 2 * side), anchor="nw", font=self.font(),
                         fill=palette["text_muted"])


class SplashScreen:
    """A borderless window in the middle of the screen while a program starts.

    ``image`` is a ``PhotoImage`` or the path of a picture. ``update`` and the constructor draw at once by handling the
    waiting events, so a start that never reaches ``mainloop`` shows its steps. It stays for ``min_ms`` milliseconds at
    least; ``on_close()`` runs when it has gone, for example ``root.deiconify``, and not when the program ended first."""

    IMAGE_BOX = (320, 160)  # the most room a picture gets, in design pixels

    def __init__(self, master: tk.Misc, title: str, text: str = "Starting", image: tk.PhotoImage | str | None = None, min_ms: int = 800,
                 width: int = 420, on_close: Callable[[], Any] | None = None) -> None:
        self.min_ms = ctl.whole(min_ms, "min_ms", 0)
        ctl.whole(width, "width", 160)
        picture = self._picture(master, image, width)
        self.on_close = on_close
        self._closing = False
        self.window = tk.Toplevel(master, borderwidth=0, highlightthickness=0)
        self.window.withdraw()
        self.window.overrideredirect(True)
        try:
            self.window.attributes("-topmost", True)
        except tk.TclError:
            pass  # a window manager without the attribute
        self._panel = _SplashPanel(self.window, str(title), StatusPanel._line(text), picture, width)
        self._panel.pack(fill="both", expand=True)
        self._bar = _SplashBar(self._panel, indeterminate=True, height=6)
        side = self._panel.px(28)
        thick = max(self._panel.px(6), self._bar._thick())  # a classic bar lies in a trough and needs more room
        self._bar.place(x=side, y=self._panel.bar_y - (thick - self._panel.px(6)) // 2, relwidth=1, width=-2 * side, height=thick)
        look.follow(self._bar, self._bar.invalidate)  # once more after the panel, whose colour is behind it
        self.window.update_idletasks()
        wide, high = self._panel.winfo_reqwidth(), self._panel.winfo_reqheight()
        x, y = (self.window.winfo_screenwidth() - wide) // 2, (self.window.winfo_screenheight() - high) // 2
        self.window.geometry(f"{wide}x{high}+{max(0, x)}+{max(0, y)}")
        self.window.deiconify()
        self.window.lift()
        self._began = time.monotonic()
        self._draw_now()

    def _picture(self, master: tk.Misc, image: tk.PhotoImage | str | None, width: int) -> tk.PhotoImage | None:
        if image is None or image == "":
            return None
        if isinstance(image, tk.PhotoImage):
            return image
        if not isinstance(image, str):
            raise ValueError(f"image must be a PhotoImage or the path of a picture, not {image!r}")
        source = imaging.open_picture(master, image)
        most = look.px(master, min(self.IMAGE_BOX[0], width - 56)), look.px(master, self.IMAGE_BOX[1])
        scale = min(1.0, most[0] / source.width, most[1] / source.height)
        return source.render("contain", max(1, round(source.width * scale)), max(1, round(source.height * scale)), at_most=True)

    @property
    def is_open(self) -> bool:
        return look.alive(self.window)

    def update(self, text: str | None = None, fraction: float | None = None) -> None:
        """Show what is being done and how much is done, from 0.0 to 1.0. None leaves either as it is. Until the first
        fraction the bar runs to and fro. After the splash screen has gone this does nothing."""
        if fraction is not None and not 0 <= ctl.number(fraction, "fraction") <= 1 + 1e-9:
            raise ValueError(f"fraction must be from 0.0 to 1.0, not {fraction!r}")
        if not self.is_open:
            return
        if text is not None:
            self._panel.text = StatusPanel._line(text)
            self._panel.redraw()
        if fraction is not None:
            self._bar.jump(min(1.0, float(fraction)))
        self._draw_now()

    def _draw_now(self) -> None:
        try:
            self.window.update()
        except tk.TclError:
            if self.is_open:  # otherwise an event that was waiting ended the program
                raise

    def close(self) -> None:
        """Take the splash screen away, once it has been on the screen for ``min_ms``. Returns at once."""
        if self._closing or not self.is_open:
            return
        self._closing = True
        left = self.min_ms - (time.monotonic() - self._began) * 1000
        if left > 0:
            look.later(self.window, self._finish, round(left) + 1)
        else:
            self._finish()

    def _finish(self) -> None:
        self.window.destroy()
        if self.on_close is not None:
            self.on_close()


__all__ = ["ActionItem", "AppWindow", "BarMenu", "MenuBar", "RadioItem", "SplashScreen", "StatusBar", "StatusPanel"]
