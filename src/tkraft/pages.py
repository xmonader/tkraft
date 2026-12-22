"""Stacked pages, a wizard and closable document tabs (standard library only).

``PageStack`` shows one of its pages at a time, without tabs; switch from code with ``show``,
``next`` and ``back``. Pages are frames created with the stack as their master and added with
``add``.

``Wizard`` is a ``PageStack`` with a bar of Back, Next and Finish buttons. A page may have a check
(``page.on_check = function``) that runs before Next or Finish: return False, or a message to
show, to stay on the page.

``DocumentTabs`` is a tab strip with a close button on each tab. Middle-click closes a tab, a drag
moves it, arrows scroll the strip when there are too many tabs, Left, Right and Delete work when the
strip has the keyboard focus (Tab reaches it), and ``on_close(page)`` may return
False to keep a tab. ``open_document`` adds a page made by a frame class at run time.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from typing import Any

from . import look as look

DRAG_DISTANCE = 4


class PageStack(tk.Frame):
    """Pages on top of each other; one is visible."""

    def __init__(self, master: tk.Misc, theme: Any = None, **options: Any) -> None:
        super().__init__(master, **options)
        self.theme = theme
        self.pages: list[tk.Widget] = []
        self.titles: dict[tk.Widget, str] = {}
        self.current: tk.Widget | None = None
        self.on_changed: Callable[[PageStack, int], None] | None = None
        self.area: tk.Misc = self  # where pages are placed; a wizard puts them above its button bar

    def add(self, page: tk.Widget, text: str = "") -> None:
        self.insert(len(self.pages), page, text)

    def insert(self, index: int, page: tk.Widget, text: str = "") -> None:
        if page in self.pages:
            raise ValueError(f"{page} is already a page of this stack")
        if page.master is not self:
            raise ValueError("a page must be created with its stack as its master")
        self.pages.insert(index, page)
        self.titles[page] = text
        page.place_forget()
        if self.current is None:
            self.show(page)
        else:
            self.refresh()

    def remove(self, page: tk.Widget) -> None:
        index = self.pages.index(page)
        self.pages.remove(page)
        self.titles.pop(page, None)
        page.place_forget()
        if page is self.current:
            self.current = None
            if self.pages:
                self.show(self.pages[min(index, len(self.pages) - 1)])
            else:
                self._changed()
        else:
            self.refresh()

    def index(self, page: tk.Widget | None = None) -> int:
        """The position of ``page``, or of the current page (-1 when there is none)."""
        target = self.current if page is None else page
        return self.pages.index(target) if target in self.pages else -1

    def title(self, page: tk.Widget) -> str:
        return self.titles[page]

    def set_title(self, page: tk.Widget, text: str) -> None:
        self.titles[page] = text
        self._changed(notify=False)

    def move(self, page: tk.Widget, index: int) -> None:
        self.pages.remove(page)
        self.pages.insert(max(0, min(index, len(self.pages))), page)
        self._changed(notify=False)

    def show(self, page: tk.Widget | int) -> None:
        target = self.pages[page] if isinstance(page, int) else page
        if target not in self.pages:
            raise ValueError(f"{target} is not a page of this stack")
        if target is self.current:
            return
        if self.current is not None:
            self.current.place_forget()
        self.current = target
        target.place(in_=self.area, x=0, y=0, relwidth=1, relheight=1)
        target.lift()
        self._changed()

    def next(self) -> bool:
        index = self.index()
        if 0 <= index < len(self.pages) - 1:
            self.show(index + 1)
            return True
        return False

    def back(self) -> bool:
        index = self.index()
        if index > 0:
            self.show(index - 1)
            return True
        return False

    def _changed(self, notify: bool = True) -> None:
        self.refresh()
        if notify and self.on_changed is not None:
            self.on_changed(self, self.index())

    def refresh(self) -> None:
        """Bring anything that shows the pages (a button bar, a tab strip) up to date."""


class Wizard(PageStack):
    """A page stack with Back, Next and Finish buttons and a check per page."""

    def __init__(
        self,
        master: tk.Misc,
        back_text: str = "Back",
        next_text: str = "Next",
        finish_text: str = "Finish",
        bar_height: int = 44,
        theme: Any = None,
        **options: Any,
    ) -> None:
        super().__init__(master, theme=theme, **options)
        self.on_finish: Callable[[Wizard], None] | None = None
        self.bar = tk.Frame(self, height=bar_height)
        self.bar.pack_propagate(False)
        self.bar.pack(side="bottom", fill="x")
        self.area = tk.Frame(self)
        self.area.pack(side="top", fill="both", expand=True)
        self.pack_propagate(False)  # the wizard keeps the size it was given, not its buttons
        self.step = tk.Label(self.bar, anchor="w")
        self.finish_button = tk.Button(self.bar, text=finish_text, command=self.finish)
        self.next_button = tk.Button(self.bar, text=next_text, command=self.go_next)
        self.back_button = tk.Button(self.bar, text=back_text, command=self.back)
        self.message = tk.Label(self.bar, anchor="e")
        # Buttons are packed first: a narrow wizard shortens its labels, never its buttons.
        for button in (self.finish_button, self.next_button, self.back_button):
            button.pack(side="right", padx=4, pady=6)
        self.step.pack(side="left", padx=8)
        self.message.pack(side="right", padx=8, fill="x", expand=True)
        self._step_wording = ""
        self.bar.bind("<Configure>", lambda _event: self._fit_step(), add="+")
        if theme is not None:
            theme.bind(self.bar, background="surface_alt")
            theme.bind(self.step, background="surface_alt", foreground="text_muted")
            theme.bind(self.message, background="surface_alt", foreground="danger")
        look.follow(self, self._restyle_bar)
        self.refresh()

    def check(self) -> bool:
        """Run the current page's check; a False or a message stops the wizard (the message shows)."""
        page = self.current
        verdict = getattr(page, "on_check", None)() if callable(getattr(page, "on_check", None)) else True
        if verdict is None or verdict is True:
            self.message.configure(text="")
            return True
        self.message.configure(text=verdict if isinstance(verdict, str) else "")
        return False

    def go_next(self) -> bool:
        """Next: check the page, then move on. False when the check stopped it or this is the last page."""
        if self.index() >= len(self.pages) - 1 or not self.check():
            return False
        return self.next()

    def finish(self) -> bool:
        """Finish: only from the last page, and only when its check passes."""
        if not self.pages or self.index() != len(self.pages) - 1 or not self.check():
            return False
        if self.on_finish is not None:
            self.on_finish(self)
        return True

    def back(self) -> bool:
        self.message.configure(text="")
        return super().back()

    def _restyle_bar(self) -> None:
        if not hasattr(self, "bar"):
            return
        palette = look.colours(self)
        self.bar.configure(background=palette["surface_alt"])
        self.step.configure(background=palette["surface_alt"], foreground=palette["text_muted"])
        self.message.configure(background=palette["surface_alt"], foreground=palette["danger"])
        for button in (self.back_button, self.next_button, self.finish_button):
            button.configure(
                background=palette["surface"], foreground=palette["text"],
                activebackground=palette["surface_alt"], activeforeground=palette["text"],
                disabledforeground=palette["text_disabled"], highlightbackground=palette["border"],
                highlightcolor=palette["accent"], relief="flat", borderwidth=1, padx=8,
            )

    def refresh(self) -> None:
        if not hasattr(self, "bar"):
            return
        self._restyle_bar()
        index, count = self.index(), len(self.pages)
        last = count > 0 and index == count - 1
        self.back_button.configure(state="normal" if index > 0 else "disabled")
        self.next_button.configure(state="normal" if 0 <= index < count - 1 else "disabled")
        self.finish_button.configure(state="normal" if last else "disabled")
        shown = self.titles.get(self.current, "") if self.current is not None else ""
        self._step_wording = (index + 1, count, shown) if count else ""
        self._fit_step()

    def _fit_step(self) -> None:
        """Show the step label whole: the longest of three wordings that fits, or none at all."""
        if not self._step_wording:
            self.step.configure(text="")
            self.step.pack_forget()
            return
        number, count, title = self._step_wording
        wordings = [f"Step {number} of {count}" + (f": {title}" if title else ""), f"Step {number} of {count}", f"{number}/{count}"]
        taken = sum(button.winfo_reqwidth() + 8 for button in (self.finish_button, self.next_button, self.back_button))
        room = self.bar.winfo_width() - taken - 16  # the label's own padx
        if self.bar.winfo_width() <= 1:  # not laid out yet: show the long form, the first resize refits
            room = 10 ** 6
        font = str(self.step.cget("font"))
        fits = next((text for text in wordings if int(self.tk.call("font", "measure", font, text)) <= room), "")
        if not fits:
            self.step.configure(text="")
            self.step.pack_forget()
            return
        self.step.configure(text=fits)
        if not self.step.winfo_manager():
            self.step.pack(side="left", padx=8, before=self.message)


class DocumentTabs(tk.Frame):
    """Document tabs with close buttons, drag to reorder and a scrolling strip."""

    ARROW_WIDTH = 22

    def __init__(self, master: tk.Misc, tab_height: int = 28, theme: Any = None, **options: Any) -> None:
        super().__init__(master, **options)
        self.theme = theme
        self.pages: list[tk.Widget] = []
        self.current: tk.Widget | None = None
        self.on_changed: Callable[[DocumentTabs, tk.Widget | None], None] | None = None
        self.on_close: Callable[[tk.Widget], Any] | None = None
        self._tabs: dict[tk.Widget, tk.Frame] = {}
        self._text: dict[tk.Widget, str] = {}
        self._closable: dict[tk.Widget, bool] = {}
        self._first = 0
        self._drag: dict[str, Any] | None = None
        self._queued = False
        self.pack_propagate(False)
        self.strip = tk.Frame(self, height=tab_height)
        self.strip.pack_propagate(False)
        self.strip.pack(side="top", fill="x")
        self.left = tk.Label(self.strip, text="\u2039", width=2)
        self.right = tk.Label(self.strip, text="\u203a", width=2)
        self.tabs = tk.Frame(self.strip)
        self.tabs.pack(side="left", fill="both", expand=True)
        self.body = tk.Frame(self)
        self.body.pack(side="top", fill="both", expand=True)
        self.left.bind("<Button-1>", lambda _event: self._scroll(-1))
        self.right.bind("<Button-1>", lambda _event: self._scroll(1))
        self.strip.bind("<Configure>", lambda _event: self._layout_later())
        self.tabs.configure(takefocus=1)
        self._focused = False
        self.tabs.bind("<Left>", lambda _event: self._step(-1))
        self.tabs.bind("<Right>", lambda _event: self._step(1))
        self.tabs.bind("<Delete>", lambda _event: self._close_current())
        self.tabs.bind("<FocusIn>", lambda _event: self._set_focused(True))
        self.tabs.bind("<FocusOut>", lambda _event: self._set_focused(False))
        self._middle = 3 if self.tk.call("tk", "windowingsystem") == "aqua" else 2
        look.follow(self, self._restyle)
        self._restyle()

    # -- pages -----------------------------------------------------------------------------

    def add(self, page: tk.Widget, text: str = "", closable: bool = True) -> None:
        if page in self.pages:
            raise ValueError(f"{page} is already a document of these tabs")
        if page.master is not self:
            raise ValueError("a document must be created with its tabs as its master")
        self.pages.append(page)
        self._text[page], self._closable[page] = text, closable
        page.place_forget()
        self._tabs[page] = self._make_tab(page)
        self.select(page)

    def open_document(
        self, factory: Callable[..., tk.Widget], text: str = "", closable: bool = True, **options: Any
    ) -> tk.Widget:
        """Create a document with ``factory(tabs, **options)`` (a frame class) and show it."""
        page = factory(self, **options)
        self.add(page, text, closable)
        return page

    def text(self, page: tk.Widget) -> str:
        return self._text[page]

    def set_text(self, page: tk.Widget, text: str) -> None:
        self._text[page] = text
        self._label_of(page).configure(text=text)
        self._layout_later()

    def index(self, page: tk.Widget | None = None) -> int:
        target = self.current if page is None else page
        return self.pages.index(target) if target in self.pages else -1

    def select(self, page: tk.Widget | int) -> None:
        target = self.pages[page] if isinstance(page, int) else page
        if target not in self.pages:
            raise ValueError(f"{target} is not a document of these tabs")
        if target is self.current:
            self._layout_later()
            return
        if self.current is not None:
            self.current.place_forget()
        self.current = target
        target.place(in_=self.body, x=0, y=0, relwidth=1, relheight=1)
        target.lift()
        self._reveal(target)
        self._restyle()
        if self.on_changed is not None:
            self.on_changed(self, target)

    def move(self, page: tk.Widget, index: int) -> None:
        self.pages.remove(page)
        self.pages.insert(max(0, min(index, len(self.pages))), page)
        self._layout_later()

    def close(self, page: tk.Widget) -> bool:
        """Close a document unless ``on_close`` returns False; the page is destroyed."""
        if page not in self.pages:
            raise ValueError(f"{page} is not a document of these tabs")
        if self.on_close is not None and self.on_close(page) is False:
            return False
        index = self.pages.index(page)
        self.pages.remove(page)
        self._tabs.pop(page).destroy()
        self._text.pop(page, None)
        self._closable.pop(page, None)
        was_current = page is self.current
        if was_current:
            self.current = None
        page.destroy()
        if was_current and self.pages:
            self.select(self.pages[min(index, len(self.pages) - 1)])
        elif was_current and self.on_changed is not None:
            self.on_changed(self, None)
        self._layout_later()
        return True

    # -- the keyboard ----------------------------------------------------------------------

    def _step(self, step: int) -> None:
        index = self.index() + step
        if self.current is not None and 0 <= index < len(self.pages):
            self.select(index)

    def _close_current(self) -> None:
        if self.current is not None and self._closable[self.current]:
            self.close(self.current)

    def _set_focused(self, focused: bool) -> None:
        self._focused = focused
        self._restyle()

    # -- tabs ------------------------------------------------------------------------------

    def _colours(self) -> dict[str, str]:
        palette = look.colours(self)
        return {
            "strip": palette["surface_alt"], "tab": palette["surface_alt"], "selected": palette["surface"],
            "text": palette["text"], "muted": palette["text_muted"],
            "focus": palette["accent"],
        }

    def _make_tab(self, page: tk.Widget) -> tk.Frame:
        tab = tk.Frame(self.tabs, borderwidth=0)
        label = tk.Label(tab, text=self._text[page], padx=8)
        label.pack(side="left", fill="y")
        if self._closable[page]:
            button = tk.Label(tab, text="\u00d7", padx=4, cursor="hand2")
            button.pack(side="left", fill="y")
            button.bind("<Button-1>", lambda _event, item=page: self.close(item))
            tab.close_button = button  # type: ignore[attr-defined]
        for part in (tab, label):
            part.bind("<ButtonPress-1>", lambda event, item=page: self._press(event, item))
            part.bind("<B1-Motion>", lambda event, item=page: self._motion(event, item))
            part.bind("<ButtonRelease-1>", lambda _event: self._release())
            if self._closable[page]:
                part.bind(f"<Button-{self._middle}>", lambda _event, item=page: self.close(item))
        tab.label = label  # type: ignore[attr-defined]
        return tab

    def _label_of(self, page: tk.Widget) -> tk.Label:
        return self._tabs[page].label  # type: ignore[attr-defined,no-any-return]

    def _restyle(self) -> None:
        marked = "accent" if self._focused else "text"  # the selected tab shows the keyboard focus
        for page, tab in self._tabs.items():
            selected = page is self.current
            parts = [tab, tab.label]  # type: ignore[attr-defined]
            if hasattr(tab, "close_button"):
                parts.append(tab.close_button)
            for part in parts:
                if self.theme is not None:
                    colours = {"background": "surface" if selected else "surface_alt"}
                    if part is not tab:
                        colours["foreground"] = marked if selected else "text_muted"
                    self.theme.bind(part, **colours)
                else:
                    plain = self._colours()
                    part.configure(background=plain["selected" if selected else "tab"])
                    if part is not tab:
                        part.configure(foreground=plain[("focus" if self._focused else "text") if selected else "muted"])
        for part in (self.strip, self.tabs, self.left, self.right):
            if self.theme is not None:
                self.theme.bind(part, background="surface_alt")
            else:
                part.configure(background=self._colours()["strip"])
        for part in (self.left, self.right):
            if self.theme is not None:
                self.theme.bind(part, foreground="text")

    def _layout_later(self) -> None:
        if not self._queued:
            self._queued = True
            self._root().after_idle(self._layout)  # on the root: a job of a destroyed widget is an error in Tk

    def _layout(self) -> None:
        self._queued = False
        if not self.winfo_exists():
            return
        self.update_idletasks()
        for tab in self._tabs.values():
            tab.pack_forget()
        available = self.strip.winfo_width()
        widths = {page: self._tabs[page].winfo_reqwidth() for page in self.pages}
        overflow = sum(widths.values()) > available > 1
        for arrow in (self.left, self.right):
            arrow.pack_forget()
        if overflow:
            self.left.pack(side="left", fill="y", before=self.tabs)
            self.right.pack(side="right", fill="y")
            available -= 2 * self.ARROW_WIDTH
        self._first = max(0, min(self._first, max(0, len(self.pages) - 1)))
        if not overflow:
            self._first = 0
        used = 0
        for page in self.pages[self._first:]:
            if overflow and used + widths[page] > available and used > 0:
                break
            self._tabs[page].pack(side="left", fill="y")
            used += widths[page]
        self._restyle()

    def hidden_tabs(self) -> list[tk.Widget]:
        """The documents whose tab does not fit in the strip now."""
        return [page for page in self.pages if not self._tabs[page].winfo_manager()]

    def _scroll(self, step: int) -> None:
        self._first = max(0, min(self._first + step, len(self.pages) - 1))
        self._layout()

    def _reveal(self, page: tk.Widget) -> None:
        """Scroll the strip so the tab of ``page`` is shown."""
        self._layout()
        position = self.pages.index(page)
        if position < self._first:
            self._first = position
            self._layout()
        guard = len(self.pages)
        while page in self.hidden_tabs() and self._first < position and guard:
            self._first += 1
            self._layout()
            guard -= 1

    # -- drag to reorder -------------------------------------------------------------------

    def _press(self, event: tk.Event, page: tk.Widget) -> None:
        self.select(page)
        self._drag = {"page": page, "x": event.x_root, "moved": False}

    def _motion(self, event: tk.Event, page: tk.Widget) -> None:
        drag = self._drag
        if drag is None or drag["page"] is not page:
            return
        if not drag["moved"] and abs(event.x_root - drag["x"]) < DRAG_DISTANCE:
            return
        drag["moved"] = True
        pointer = event.x_root
        for _ in range(len(self.pages)):  # one step per neighbour the pointer has passed
            for other in self.pages:
                tab = self._tabs[other]
                if other is page or not tab.winfo_manager():
                    continue
                middle = tab.winfo_rootx() + tab.winfo_width() // 2
                here, there = self.pages.index(page), self.pages.index(other)
                if (there > here and pointer > middle) or (there < here and pointer < middle):
                    self.move(page, there)
                    self._layout()
                    break
            else:
                return

    def _release(self) -> None:
        self._drag = None
