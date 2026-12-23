"""Stacked pages, a wizard and closable document tabs (standard library only). The colours come from
the attached theme; a ``theme`` argument is kept on the widget for the program's own use.

``PageStack`` shows one of its pages at a time, without tabs; switch from code with ``show``,
``next`` and ``back``. Pages are frames created with the stack as their master and added with
``add``.

``Wizard`` is a ``PageStack`` with the numbered steps above the page and Back and Next below it; on the last
page Finish takes the place of Next. A click on a finished step goes back to it. A page may have a check
(``page.on_check = function``) that runs before Next or Finish: return False, or a message to
show, to stay on the page.

``DocumentTabs`` is a tab strip; the selected tab and the one under the pointer show a close button. Middle-click
closes a tab, a drag moves it. With too many tabs arrows scroll the strip and a menu lists every document. Left, Right and Delete work when the
strip has the keyboard focus (Tab reaches it), and ``on_close(page)`` may return
False to keep a tab. ``open_document`` adds a page made by a frame class at run time.
"""

from __future__ import annotations

import time
import tkinter as tk
from collections.abc import Callable
from tkinter import ttk
from typing import Any

from . import ctl as ctl
from . import icons as icons
from . import look as look
from . import overlay as overlay
from . import paint as paint
from .navigation import MenuItem, PopupMenu, Stepper
from .tooltip import Tooltip

DRAG_DISTANCE = 4
TAB_WIDTH = 200  # a longer title is cut, and shown whole in a tooltip


class PageStack(tk.Frame):
    """Pages on top of each other; one is visible."""

    def __init__(self, master: tk.Misc, theme: Any = None, **options: Any) -> None:
        super().__init__(master, **options)
        self._ground = overlay.Ground(self, chosen="background" in options or "bg" in options, repaint=self._restyle)
        self.theme = theme
        self.pages: list[tk.Widget] = []
        self.titles: dict[tk.Widget, str] = {}
        self.current: tk.Widget | None = None
        self.on_changed: Callable[[PageStack, int], None] | None = None
        self.area: tk.Misc = self  # where pages are placed; a wizard puts them above its button bar
        look.follow(self, self._restyle)
        self._restyle()

    def _restyle(self) -> None:
        self._ground.paint()

    def add(self, page: tk.Widget, text: str = "") -> None:
        self.insert(len(self.pages), page, text)

    def insert(self, index: int, page: tk.Widget, text: str = "") -> None:
        if page in self.pages:
            raise ValueError(f"{page} is already a page of this stack")
        if page.master is not self:
            raise ValueError("a page must be created with its stack as its master")
        self.pages.insert(index, page)
        self.titles[page] = text
        self._ground.add(page)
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
    """A page stack with numbered steps, Back, Next and Finish buttons and a check per page."""

    STEP_ROOM = 44  # the least width of one step, in design pixels, for the row of steps to show

    def __init__(
        self,
        master: tk.Misc,
        back_text: str = "Back",
        next_text: str = "Next",
        finish_text: str = "Finish",
        bar_height: int = 58,
        theme: Any = None,
        show_steps: bool = True,
        **options: Any,
    ) -> None:
        super().__init__(master, theme=theme, **options)
        self.on_finish: Callable[[Wizard], None] | None = None
        self.show_steps = bool(show_steps)
        self.stepper = Stepper(self, interactive=True)
        self.stepper.on_select = self._go_back_to
        self.bar = tk.Frame(self, height=look.px(self, bar_height), borderwidth=0)
        self.bar.pack_propagate(False)
        self.bar.pack(side="bottom", fill="x")
        self.rule = tk.Frame(self, height=look.px(self, 1), borderwidth=0)
        self.rule.pack(side="bottom", fill="x")
        self.message = tk.Label(self, anchor="w", justify="left", borderwidth=0, padx=look.px(self, 16), pady=look.px(self, 8))
        self.area = tk.Frame(self)
        self.area.pack(side="top", fill="both", expand=True)
        self._ground.add(self.area)
        self.pack_propagate(False)  # the wizard keeps the size it was given, not its buttons
        self.step = tk.Label(self.bar, anchor="w", borderwidth=0, padx=0)
        self.finish_button = ttk.Button(self.bar, text=finish_text, command=self._finish_pressed, style="Accent.TButton")
        self.next_button = ttk.Button(self.bar, text=next_text, command=self.go_next, style="Accent.TButton")
        self.back_button = ttk.Button(self.bar, text=back_text, command=self.back)
        self._step_wording: Any = ""
        self.bar.bind("<Configure>", lambda _event: self._fit_step(), add="+")
        self.bind("<Configure>", self._resized, add="+")
        self._restyle()
        self.refresh()

    def check(self) -> bool:
        """Run the current page's check; a False or a message stops the wizard (the message shows)."""
        page = self.current
        verdict = getattr(page, "on_check", None)() if callable(getattr(page, "on_check", None)) else True
        if verdict is None or verdict is True:
            self._say("")
            return True
        self._say(verdict if isinstance(verdict, str) else "")
        return False

    def _say(self, text: str) -> None:
        """Show what stopped the wizard on a line of its own above the buttons; an empty text removes the line."""
        self.message.configure(text=text)
        if text:
            self.message.pack(side="bottom", fill="x", after=self.rule)
        else:
            self.message.pack_forget()

    def go_next(self) -> bool:
        """Next: check the page, then move on. False when the check stopped it or this is the last page."""
        if self.index() >= len(self.pages) - 1 or not self.check():
            return False
        self._moved_at = time.monotonic()
        return self.next()

    FINISH_AFTER_MS = 400
    _moved_at = float("-inf")

    def _finish_pressed(self) -> None:
        """Finish stands where Next was: the second press of a double click on Next is not meant for it."""
        if (time.monotonic() - self._moved_at) * 1000 >= self.FINISH_AFTER_MS:
            self.finish()

    def finish(self) -> bool:
        """Finish: only from the last page, and only when its check passes."""
        if not self.pages or self.index() != len(self.pages) - 1 or not self.check():
            return False
        if self.on_finish is not None:
            self.on_finish(self)
        return True

    def back(self) -> bool:
        self._say("")
        return super().back()

    def _go_back_to(self, index: int) -> None:
        self._say("")
        self.show(index)

    def _resized(self, event: tk.Event) -> None:
        if event.widget is self:
            self.message.configure(wraplength=max(1, event.width - 2 * look.px(self, 16)))
            self._place_steps(event.width)

    def _place_steps(self, width: int) -> None:
        """The row of steps is there when there are several and they have room."""
        count = len(self.pages)
        if self.show_steps and count > 1 and width >= count * look.px(self, self.STEP_ROOM) + look.px(self, 32):
            self.stepper.pack(side="top", fill="x", padx=look.px(self, 16), pady=look.px(self, 12), before=self.area)
        else:
            self.stepper.pack_forget()

    def _restyle(self) -> None:
        super()._restyle()
        if hasattr(self, "bar"):
            self._restyle_bar()

    def _restyle_bar(self) -> None:
        palette = look.colours(self)
        back = overlay.fill_of(self)
        self.bar.configure(background=back)
        self.rule.configure(background=palette["border"])
        self.step.configure(background=back, foreground=palette["text_muted"])
        self.message.configure(background=look.blend(self, back, palette["danger"], 0.1), foreground=palette["danger"])
        self.stepper.invalidate()

    def refresh(self) -> None:
        if not hasattr(self, "bar"):
            return
        index, count = self.index(), len(self.pages)
        last = count > 0 and index == count - 1
        self.back_button.configure(state="normal" if index > 0 else "disabled")
        self.next_button.configure(state="normal" if 0 <= index < count - 1 else "disabled")
        self.finish_button.configure(state="normal" if last else "disabled")
        shown, other = (self.finish_button, self.next_button) if last else (self.next_button, self.finish_button)
        try:
            focused = self.focus_get() is other
        except KeyError:
            focused = False
        self.back_button.pack_forget()
        other.pack_forget()
        # Buttons are packed first: a narrow wizard shortens its label, never its buttons.
        shown.pack(side="right", padx=(look.px(self, 8), look.px(self, 16)), before=self.step if self.step.winfo_manager() else None)
        self.back_button.pack(side="right", after=shown)
        if focused:
            shown.focus_set()  # the button under the user's fingers changed its name
        if count:
            self.stepper.steps = [self.titles.get(page) or f"Step {number}" for number, page in enumerate(self.pages, 1)]
            self.stepper.value = max(0, index)
        self._place_steps(self.winfo_width())
        title = self.titles.get(self.current, "") if self.current is not None else ""
        self._step_wording = (index + 1, count, title) if count else ""
        self._fit_step()

    def _buttons_width(self) -> int:
        shown = self.finish_button if self.finish_button.winfo_manager() else self.next_button
        return shown.winfo_reqwidth() + self.back_button.winfo_reqwidth() + look.px(self, 24)

    def _fit_step(self) -> None:
        """Show the step label whole: the longest of three wordings that fits, or none at all."""
        if not self._step_wording:
            self.step.configure(text="")
            self.step.pack_forget()
            return
        number, count, title = self._step_wording
        wordings = [f"Step {number} of {count}" + (f": {title}" if title else ""), f"Step {number} of {count}", f"{number}/{count}"]
        room = self.bar.winfo_width() - self._buttons_width() - 2 * look.px(self, 16)  # the label's own padx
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
            self.step.pack(side="left", padx=look.px(self, 16))


class DocumentTabs(tk.Frame):
    """Document tabs with close buttons, drag to reorder and a scrolling strip. The selected tab has the colour of its
    page, so the two are one surface."""

    ARROW_WIDTH = 26

    def __init__(self, master: tk.Misc, tab_height: int = 38, theme: Any = None, **options: Any) -> None:
        super().__init__(master, **options)
        self._ground = overlay.Ground(self, chosen="background" in options or "bg" in options, repaint=self._restyle)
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
        self.strip = tk.Frame(self, height=look.px(self, tab_height), borderwidth=0)
        self.strip.pack_propagate(False)
        self.strip.pack(side="top", fill="x")
        self.rule = tk.Frame(self.strip, borderwidth=0)
        self.rule.place(x=0, rely=1, anchor="sw", relwidth=1, height=look.px(self, 1))
        self.left, self.right, self.more = (tk.Label(self.strip, borderwidth=0, padx=0, cursor="hand2") for _ in range(3))
        self.menu = PopupMenu(self.more)
        self.tabs = tk.Frame(self.strip, borderwidth=0)
        self.base = tk.Frame(self.tabs, borderwidth=0)  # the same line, behind the tabs: the selected one covers it
        self.base.place(x=0, rely=1, anchor="sw", relwidth=1, height=look.px(self, 1))
        self.tabs.pack(side="left", fill="both", expand=True)
        self.body = tk.Frame(self)
        self.body.pack(side="top", fill="both", expand=True)
        self._ground.add(self.body)
        self.left.bind("<Button-1>", lambda _event: self._scroll(-1))
        self.right.bind("<Button-1>", lambda _event: self._scroll(1))
        self.more.bind("<Button-1>", lambda _event: self._list_documents())
        self._over: tk.Widget | None = None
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
        self._ground.add(page)
        page.bind("<Map>", lambda event: self._paint_tab(page) if event.widget is page else None, add="+")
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
        self._label_of(page).configure(text=self._short(text))
        self._layout_later()

    def _short(self, text: str) -> str:
        return ctl.fit_text(look.font(self), text, look.px(self, TAB_WIDTH))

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

    def _make_tab(self, page: tk.Widget) -> tk.Frame:
        def px(value: int) -> int:
            return look.px(self, value)

        tab = tk.Frame(self.tabs, borderwidth=0)
        canvas = tk.Canvas(tab, highlightthickness=0, borderwidth=0, takefocus=0)
        canvas.place(x=0, y=0, relwidth=1, relheight=1)
        canvas.bind("<Configure>", lambda _event: self._paint_tab(page))
        label = tk.Label(tab, text=self._short(self._text[page]), font=look.font(self), padx=0, pady=0, borderwidth=0)
        closable = self._closable[page]
        label.pack(side="left", padx=(px(14), px(4) if closable else px(14)), pady=(px(4), px(2)))
        parts: list[tk.Misc] = [tab, canvas, label]
        tab.canvas, tab.label = canvas, label  # type: ignore[attr-defined]
        if closable:
            button = tk.Label(tab, padx=0, pady=0, borderwidth=0, cursor="hand2")
            button.pack(side="left", padx=(0, px(8)), pady=(px(4), px(2)))
            button.bind("<Button-1>", lambda _event: self.close(page))
            button.bind("<Enter>", lambda _event: self._light_cross(page, True), add="+")
            button.bind("<Leave>", lambda _event: self._light_cross(page, False), add="+")
            tab.close_button = button  # type: ignore[attr-defined]
        tab.cross = False  # type: ignore[attr-defined]  # whether the pointer is on the close button
        for part in parts:
            part.bind("<ButtonPress-1>", lambda event: self._press(event, page))
            part.bind("<B1-Motion>", lambda event: self._motion(event, page))
            part.bind("<ButtonRelease-1>", lambda _event: self._release())
            if closable:
                part.bind(f"<Button-{self._middle}>", lambda _event: self.close(page))
        tab.bind("<Enter>", lambda _event: self._set_over(page), add="+")
        tab.bind("<Leave>", lambda event: self._left_tab(event, page), add="+")
        Tooltip(label, lambda: self._text.get(page, "") if label.cget("text") != self._text.get(page) else "")
        return tab

    def _label_of(self, page: tk.Widget) -> tk.Label:
        return self._tabs[page].label  # type: ignore[attr-defined,no-any-return]

    def _set_over(self, page: tk.Widget | None) -> None:
        before, self._over = self._over, page
        for changed in {before, page}:
            if changed is not None and changed in self._tabs:
                self._paint_tab(changed)

    def _left_tab(self, event: tk.Event, page: tk.Widget) -> None:
        """Moving onto the title or the cross also leaves the frame, but the pointer is still over the tab."""
        tab = self._tabs.get(page)
        if tab is None or not (0 <= event.x < tab.winfo_width() and 0 <= event.y < tab.winfo_height()):
            self._set_over(None)

    def _light_cross(self, page: tk.Widget, lit: bool) -> None:
        if page in self._tabs:
            self._tabs[page].cross = lit  # type: ignore[attr-defined]
            self._paint_tab(page)

    def _paint_tab(self, page: tk.Widget) -> None:
        """A tab with rounded upper corners in the colour of its page, or a lit box under the pointer."""
        tab = self._tabs.get(page)
        if tab is None or not tab.winfo_exists():
            return
        palette = look.colours(self)
        canvas, width, height, line = tab.canvas, tab.winfo_width(), tab.winfo_height(), look.px(self, 1)  # type: ignore[attr-defined]
        classic = paint.shape_of(self).classic  # raised tabs on the grey of the window; the chosen one is taller and joined to its page
        selected, over, strip = page is self.current, page is self._over, palette["window" if classic else "surface_alt"]
        fill = overlay.fill_of(page) if selected else strip if classic else look.blend(self, strip, palette["text"], 0.07) if over else strip
        ink = palette["accent" if self._focused else "text"] if selected else palette["text" if over else "text_muted"]
        canvas.delete("all")
        canvas.configure(background=strip)
        pictures = []
        if width > 8 and height > 8:
            gap = look.px(self, 4)
            if classic:
                low = 0 if selected else look.px(self, 2)
                deep = 2 * paint.unit_of(self) + line  # the lower edge of the box is out of sight: the tab is open below
                pictures.append(paint.box(self, width, height - gap - low + deep, look.px(self, 8), fill, corners="top", relief="raised"))
                canvas.create_image(0, gap + low, image=pictures[0], anchor="nw")
                if not selected:
                    canvas.create_rectangle(0, height - line, width, height, fill=palette["border"], width=0)
            elif selected:
                edge = palette["accent" if self._focused else "border"]
                pictures.append(paint.box(self, width, height - gap, look.px(self, 8), fill, edge, line, corners="top"))
                canvas.create_image(0, gap, image=pictures[0], anchor="nw")
                canvas.create_rectangle(line, height - line, width - line, height, fill=fill, width=0)  # open to the page
            else:
                canvas.create_rectangle(0, height - line, width, height, fill=palette["border"], width=0)
                if over:
                    pictures.append(paint.box(self, width - line, height - 2 * gap, look.px(self, 6), fill))
                    canvas.create_image(0, gap, image=pictures[0], anchor="nw")
        for part in (tab, tab.label):  # type: ignore[attr-defined]
            part.configure(background=fill)
        tab.label.configure(foreground=ink)  # type: ignore[attr-defined]
        button = getattr(tab, "close_button", None)
        if button is not None:
            size, lit = look.px(self, 20), tab.cross and over  # type: ignore[attr-defined]
            glyph = look.px(self, 12)
            points = [(size - glyph * 0.7) / 2, (size + glyph * 0.7) / 2]
            colour = palette["text" if lit else "text_muted"] if selected or over else ""
            thick = max(1.3, 1.4 * look.px(self, 100) / 100)
            back = look.blend(self, fill, palette["text"], 0.12) if lit else fill
            pictures.append(self._cross(size, points, thick, colour, back, fill))
            button.configure(background=fill, image=pictures[-1])
        tab.pictures = pictures  # type: ignore[attr-defined]

    def _cross(self, size: int, points: list[float], thick: float, colour: str, back: str, fill: str) -> tk.PhotoImage:
        """The close mark on its box; without a colour the same room, empty."""
        if not colour:
            return paint.box(self, size, size, 0, fill)
        near, far = points
        lines = [([(near, near), (far, far)], thick, colour), ([(near, far), (far, near)], thick, colour)]
        if back != fill:
            middle = size / 2
            lines.insert(0, ([(middle, middle)], size - 1, back))
        return paint.strokes(self, size, size, lines)

    def _restyle(self) -> None:
        self._ground.paint()
        palette = look.colours(self)
        strip = palette["window" if paint.shape_of(self).classic else "surface_alt"]
        for part in (self.strip, self.tabs):
            part.configure(background=strip)
        for line in (self.rule, self.base):
            line.configure(background=palette["border"])
        for part, name in ((self.left, "chevron_left"), (self.right, "chevron_right"), (self.more, "chevron_down")):
            part.configure(background=strip, image=icons.image(self, name, look.px(self, 16), palette["text_muted"]))
        for page in self._tabs:
            self._paint_tab(page)

    def _list_documents(self) -> None:
        """The menu of every document, also of those whose tab is out of sight."""
        if self.menu.is_open:
            self.menu.close()
            return
        self.menu.items = [MenuItem(self._short(self._text[page]) or "Untitled", lambda page=page: self.select(page), checked=page is self.current)
                           for page in self.pages]
        self.menu.open(align="right")

    def _layout_later(self) -> None:
        if not self._queued:
            self._queued = True
            look.later(self, self._layout)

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
        for arrow in (self.left, self.right, self.more):
            arrow.pack_forget()
        if overflow:
            wide = look.px(self, self.ARROW_WIDTH)
            room = {"ipadx": (wide - look.px(self, 16)) // 2, "pady": (0, look.px(self, 1)), "fill": "y"}
            self.left.pack(side="left", before=self.tabs, **room)
            self.more.pack(side="right", before=self.tabs, **room)
            self.right.pack(side="right", before=self.tabs, **room)
            available -= 3 * wide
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
