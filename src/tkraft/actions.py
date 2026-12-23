"""Shared actions for generated forms (standard library only).

An ``Action`` is one command with a caption, shortcut, image, tooltip, enabled state and checked
state. Menu items, buttons and toolbar tools are *linked* to it, and from then on:

* the action's handler (``action.command``) runs when any of them is used or the shortcut is
  pressed; the control's own command is not used;
* the action's caption, image and tooltip win over the control's own as soon as they are not
  empty, and the control keeps its own where the action's is empty;
* the control is enabled exactly when the action is, and a disabled action does not run from its
  shortcut either;
* ``checked`` is shown by check menu items, toggle tools and (as a pressed look) buttons.

Setting ``enabled``, ``checked``, ``text``, ``image``, ``tooltip`` or ``shortcut`` at run time
updates every linked control.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from tkinter import ttk
from typing import Any

from . import tooltip


def split_caption(caption: str) -> tuple[str, int | None]:
    """Label and underline index of a caption with an ``&`` mnemonic (``&&`` is a literal &)."""
    label: list[str] = []
    underline: int | None = None
    index = 0
    while index < len(caption):
        char = caption[index]
        if char == "&":
            following = caption[index + 1 : index + 2]
            if following == "&":
                label.append("&")
                index += 2
                continue
            if following and underline is None:
                underline = len(label)
            index += 1
            continue
        label.append(char)
        index += 1
    return "".join(label), underline


def describe_shortcut(sequence: str) -> str:
    """``<Control-Shift-s>`` as ``Ctrl+Shift+S``, for a menu's accelerator column."""
    if not sequence:
        return ""
    parts = sequence.strip("<>").split("-")
    names = {"Control": "Ctrl", "Mod1": "Cmd", "Return": "Enter", "Prior": "PageUp", "Next": "PageDown"}
    shown = [names.get(part, part) for part in parts[:-1] if part not in {"Key", "KeyPress"}]
    key = parts[-1]
    shown.append(names.get(key, key.upper() if len(key) == 1 else key))
    return "+".join(shown)


def key_sequences(sequence: str) -> list[str]:
    """The binding plus its shifted-letter twin, so Caps Lock does not defeat ``<Control-s>``."""
    last = sequence[1:-1].rsplit("-", 1)[-1]
    if len(last) == 1 and last.islower():
        return [sequence, f"{sequence[:-2]}{last.upper()}>"]
    return [sequence]


@dataclass
class _Link:
    apply: Callable[[Action], None]
    alive: Callable[[], bool]


def _exists(widget: tk.Misc) -> bool:
    """Whether a widget is still there (False, not an error, once its application is destroyed)."""
    try:
        return bool(widget.winfo_exists())
    except tk.TclError:
        return False


class Action:
    """One command shared by every control linked to it (see the module text)."""

    def __init__(
        self,
        master: tk.Misc,
        text: str = "",
        shortcut: str = "",
        image: Any = "",
        tooltip: str = "",
        enabled: bool = True,
        checkable: bool = False,
        checked: bool = False,
    ) -> None:
        self.master = master
        self.command: Callable[[], Any] | None = None
        self.checkable = checkable
        self._text = text
        self._image = image
        self._tooltip = tooltip
        self._enabled = bool(enabled)
        self._checked = bool(checked)
        self._shortcut = ""
        self._links: list[_Link] = []
        self._bound: set[str] = set()
        self.shortcut = shortcut

    # -- state: every setter updates the linked controls ------------------------------------

    @property
    def text(self) -> str:
        return self._text

    @text.setter
    def text(self, value: str) -> None:
        self._text = value
        self._refresh()

    @property
    def image(self) -> Any:
        return self._image

    @image.setter
    def image(self, value: Any) -> None:
        self._image = value
        self._refresh()

    @property
    def tooltip(self) -> str:
        return self._tooltip

    @tooltip.setter
    def tooltip(self, value: str) -> None:
        self._tooltip = value
        self._refresh()

    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self._enabled = bool(value)
        self._refresh()

    @property
    def checked(self) -> bool:
        return self._checked

    @checked.setter
    def checked(self, value: bool) -> None:
        self._checked = bool(value)
        self._refresh()

    @property
    def shortcut(self) -> str:
        return self._shortcut

    @shortcut.setter
    def shortcut(self, value: str) -> None:
        self._shortcut = value
        for sequence in key_sequences(value) if value else ():
            if sequence not in self._bound:
                self._bound.add(sequence)
                self.master.bind(sequence, lambda event, key=sequence: self._pressed(key, event), add="+")
        self._refresh()

    def _pressed(self, sequence: str, event: tk.Event) -> str | None:
        """A shortcut key was pressed: run the action unless it is disabled or was replaced."""
        if sequence not in (key_sequences(self._shortcut) if self._shortcut else ()):
            return None
        if sequence != self._shortcut and "Shift" not in self._shortcut and event.state & 0x1:
            return None  # the upper case twin is there for Caps Lock; with Shift it is another shortcut
        return "break" if self.invoke() else None

    # -- running ---------------------------------------------------------------------------

    def invoke(self) -> bool:
        """Run the action as a click would. Returns False (and does nothing) when it is disabled."""
        if not self._enabled:
            return False
        if self.checkable:
            self.checked = not self._checked
        if self.command is not None:
            self.command()
        return True

    # -- linking controls ------------------------------------------------------------------

    def _add(self, apply: Callable[[Action], None], alive: Callable[[], bool]) -> None:
        link = _Link(apply, alive)
        self._links = [other for other in self._links if other.alive()]  # a link holds its control
        self._links.append(link)
        apply(self)

    def _refresh(self) -> None:
        for link in list(self._links):
            if link.alive():
                link.apply(self)
            else:
                self._links.remove(link)

    def link_button(self, button: tk.Misc) -> None:
        """Link a tk or ttk Button: caption, image, enabled and (checkable) pressed look."""
        themed = isinstance(button, ttk.Button)
        button.configure(command=self.invoke)  # type: ignore[call-arg]
        relief = "" if themed else str(button.cget("relief"))
        compound = "" if themed else str(button.cget("compound"))
        own = (str(button.cget("text")), button.cget("underline"), button.cget("image"))  # ttk gives the image as a tuple
        tip = getattr(button, "_tkrad_tooltip", None) or tooltip.Tooltip(button, "")
        own_tip = tip._text if callable(tip._text) else (lambda text=tip._text: text)

        def apply(action: Action) -> None:
            options: dict[str, Any] = {}
            if action._text:
                options["text"], underline = split_caption(action._text)
                options["underline"] = -1 if underline is None else underline
            else:  # an empty action caption gives the control its own back
                options["text"], options["underline"] = own[0], own[1]
            if action._image != "":
                options["image"] = action._image
                if action._text and compound in {"", "none"} and not themed:
                    options["compound"] = "left"
            else:
                options["image"] = own[2]
            if themed:
                if action._image != "" and action._text:
                    options["compound"] = "left"
                button.state(["!disabled"] if action._enabled else ["disabled"])  # type: ignore[attr-defined]
                if action.checkable:
                    button.state(["selected" if action._checked else "!selected"])  # type: ignore[attr-defined]
            else:
                options["state"] = "normal" if action._enabled else "disabled"
                if action.checkable:
                    options["relief"] = "sunken" if action._checked else relief
            button.configure(**options)  # type: ignore[call-arg]
            tip.set_text(lambda: action._tooltip or own_tip())

        self._add(apply, lambda: _exists(button))

    def link_menu(self, menu: tk.Menu, index: int, variable: tk.Variable | None = None) -> None:
        """Link entry ``index`` of a menu: caption, accelerator, image, enabled; ``variable`` of a
        check entry follows ``checked``."""
        menu.entryconfigure(index, command=self.invoke)
        own = (menu.entrycget(index, "label"), menu.entrycget(index, "underline"), menu.entrycget(index, "image"))

        def apply(action: Action) -> None:
            options: dict[str, Any] = {"state": "normal" if action._enabled else "disabled"}
            if action._text:
                label, underline = split_caption(action._text)
                options.update(label=label, underline=-1 if underline is None else underline)
            else:
                options.update(label=own[0], underline=own[1])
            options["accelerator"] = describe_shortcut(action._shortcut)
            if action._image != "":
                options.update(image=action._image, compound="left")
            else:
                options["image"] = own[2]
            menu.entryconfigure(index, **options)
            if variable is not None:
                variable.set(action._checked)

        self._add(apply, lambda: _exists(menu))

    def link_tool(self, tool: Any) -> None:
        """Link a toolbar button (what ``navigation.Toolbar.add_button`` and ``add_toggle`` return): it runs the
        action and follows its caption, its image when that is the name of an icon, its tooltip, its enabled state
        and, for a checkable action, its checked state. A button made with an icon alone stays an icon and says
        the caption and the shortcut in its tooltip. The link ends when the button is destroyed.

        Any object can be linked that has ``set_command(function)`` (called once, with what a press must run),
        ``apply_action(action)`` (called now and after every change) and ``alive()`` (False ends the link)."""
        tool.set_command(self.invoke)
        self._add(tool.apply_action, tool.alive)
