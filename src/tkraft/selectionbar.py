"""SelectionBar: what can be done with the selected rows. Standard library only.

    bar = SelectionBar(window, actions=[("Export", export)])
    bar.add_action("Delete", delete, danger=True)
    bar.pack(fill="x")
    bar.attach(grid)          # or set bar.count yourself

The bar shows the count, the program's action buttons and a button that clears the selection. While the count
is 0 it is one pixel high and nothing on it can be reached, so it keeps its place in the layout. Escape on any of
its buttons clears the selection. ``value`` is the count.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from . import fieldbox as fieldbox
from . import look as look
from . import paint as paint
from . import press as press


class SelectionBar(look.StateOption, look.Watchable, tk.Frame):
    """A strip with the number of selected rows and buttons that act on them."""

    on_clear: Callable[[], Any] | None = None

    def __init__(self, master: tk.Misc, actions: Iterable[Any] = (), count: int = 0, text: str = "{count} selected",
                 clear_text: str = "Clear selection", state: str = "normal", **options: Any) -> None:
        self._check_state(state)
        try:
            text.format(count=0)
        except (AttributeError, IndexError, KeyError, TypeError, ValueError):
            raise ValueError(f"text must be text that may hold {{count}}, not {text!r}") from None
        super().__init__(master, borderwidth=0, highlightthickness=0, height=1, **options)
        self._init_watch()
        self._init_state(state)
        self.template = text
        self._count = 0
        self._view: Any = None
        self._gone = ""  # the binding that hears the attached view go away
        self._buttons: dict[str, press.Button] = {}
        self._allowed: dict[str, bool] = {}
        self._strip = tk.Frame(self, borderwidth=0, highlightthickness=0)
        self._backing = look.Backing(self._strip)
        gap, edge = look.px(self, 8), look.px(self, 6)
        self._label = tk.Label(self._strip, borderwidth=0, padx=0, pady=0, anchor="w")
        self._label.pack(side="left", padx=(look.px(self, 12), gap), pady=edge)
        self.clear_button = press.Button(self._strip, clear_text, self.clear, kind="ghost", icon="close")
        self.clear_button.pack(side="right", padx=(gap, edge), pady=edge)
        self.clear_button.bind("<Escape>", self._escape, add="+")
        for action in actions:
            if isinstance(action, Mapping):
                self.add_action(**action)
            else:
                self.add_action(*action)
        self.bind("<Destroy>", self._destroyed, add="+")
        look.follow(self, self.restyle)
        self.count = count
        self._apply_enabled()
        self.restyle()

    # -- actions
    def add_action(self, text: str, command: Callable[[], Any] | None = None, icon: str = "", danger: bool = False,
                   enabled: bool = True) -> press.Button:
        """Add a button after the ones there are. ``danger`` marks an action that destroys something."""
        if not isinstance(text, str) or not text or text in self._buttons:
            raise ValueError(f"text of an action must be text that no other action has, not {text!r}")
        if command is not None and not callable(command):
            raise ValueError(f"command of {text!r} must be a function, not {command!r}")
        button = press.Button(self._strip, text, command, kind="danger" if danger else "default", icon=icon)
        button.pack(side="left", padx=(0, look.px(self, 8)), pady=look.px(self, 6))
        button.bind("<Escape>", self._escape, add="+")
        self._buttons[text] = button
        self._allowed[text] = bool(enabled)
        button.set_enabled(self.enabled and self._allowed[text])
        return button

    @property
    def actions(self) -> list[str]:
        """The texts of the actions, in order."""
        return list(self._buttons)

    def button(self, text: str) -> press.Button:
        """The button of an action."""
        if text not in self._buttons:
            raise ValueError(f"there is no action {text!r}")
        return self._buttons[text]

    def set_action_enabled(self, text: str, enabled: bool) -> None:
        button = self.button(text)
        self._allowed[text] = bool(enabled)
        button.set_enabled(self.enabled and self._allowed[text])

    def remove_action(self, text: str) -> None:
        self.button(text).destroy()
        del self._buttons[text], self._allowed[text]

    # -- the count
    @property
    def count(self) -> int:
        return self._count

    @count.setter
    def count(self, count: int) -> None:
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            raise ValueError(f"count must be a whole number, 0 or more, not {count!r}")
        changed = count != self._count
        self._count = count
        self._label.configure(text=self.template.format(count=count))
        if count and not self._strip.winfo_manager():
            self._strip.pack(fill="x")
        elif not count and self._strip.winfo_manager():
            self._give_up_focus()
            self._strip.pack_forget()
            self.configure(height=1)  # Tk leaves a frame as large as it was when its last child goes
        if changed:
            self._changed()

    @property
    def value(self) -> int:
        return self._count

    @value.setter
    def value(self, count: int) -> None:
        self.count = count

    @property
    def text(self) -> str:
        """What the bar says now."""
        return str(self._label.cget("text"))

    def clear(self) -> None:
        """What the clear button does: clear the selection of the attached view, then call ``on_clear``."""
        if not self.enabled:
            return
        if self._view is not None:
            self._view.clear_selection()
        else:
            self.count = 0
        if self.on_clear is not None:
            self.on_clear()

    def _escape(self, _event: tk.Event) -> str:
        self.clear()
        return "break"

    def _give_up_focus(self) -> None:
        """A hidden button must not keep the keyboard."""
        try:
            focused = self.focus_get()
        except KeyError:  # the focus is in a list that Tk made itself
            return
        if focused is None or not str(focused).startswith(f"{self}."):
            return
        if self._view is not None and look.alive(self._view):
            getattr(self._view, "tree", self._view).focus_set()
        else:
            self.winfo_toplevel().focus_set()

    # -- the view
    def attach(self, view: Any) -> None:
        """Follow the selection of a ``DataGrid``, or of a view with ``selection``, ``clear_selection()``, ``watch`` and
        ``unwatch``. The view's ``on_select`` stays the program's own."""
        if not all(hasattr(view, name) for name in ("selection", "clear_selection", "watch", "unwatch")):
            raise ValueError(f"view must be a DataGrid or have selection, clear_selection, watch and unwatch, not {view!r}")
        self._let_go()
        self._view = view
        view.watch(self._follow)
        self._gone = view.bind("<Destroy>", self._view_destroyed, add="+")
        self._follow()

    def detach(self) -> None:
        """Stop following the view; the count goes to 0."""
        self._let_go()
        self.count = 0

    def _let_go(self) -> None:
        view, self._view = self._view, None
        if view is not None:
            view.unwatch(self._follow)
            if look.alive(view):
                look.unbind(view, "<Destroy>", self._gone)

    def _follow(self) -> None:
        if self._view is not None and look.alive(self):
            self.count = len(self._view.selection)

    def _view_destroyed(self, event: tk.Event) -> None:
        if event.widget is self._view and look.alive(self):
            self._view.unwatch(self._follow)
            self._view = None
            self.count = 0

    def _destroyed(self, event: tk.Event) -> None:
        if event.widget is self:
            self._let_go()

    # -- looking right
    def restyle(self) -> None:
        if not fieldbox.alive(self):
            return
        palette = look.colours(self)
        shape = paint.shape_of(self)
        classic = shape.classic
        outline = palette["accent"] if shape.contrast else ""  # the fill alone is too close to the page
        fill = look.ground(self, palette) if classic else palette["accent_soft"]
        self.configure(background=fieldbox.outside(self))
        self._backing.relief = "group"
        self._strip.configure(background=fill)
        self._backing.paint(fill, outline, 1)
        self._label.configure(background=fill, foreground=palette["text" if self.enabled else "text_disabled"],
                              font=look.font(self, weight="bold"))
        for button in (self.clear_button, *self._buttons.values()):
            button.invalidate()

    def _apply_enabled(self) -> None:
        self.clear_button.set_enabled(self.enabled)
        for text, button in self._buttons.items():
            button.set_enabled(self.enabled and self._allowed[text])
        self.restyle()


__all__ = ["SelectionBar"]
