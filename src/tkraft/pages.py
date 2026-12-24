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

A tab becomes a window of its own when it is dragged up or down out of the strip, through "Move to new window" in the menu
of the tab (right click, or Shift+F10 in the strip), or from code:

    left = DocumentTabs(window, group="editors")
    right = DocumentTabs(window, group="editors")
    page = left.open_document(Editor, "notes.txt")
    left.set_modified(page, True)                    # "* notes.txt" on the tab and in the title of the window
    left.detach(page)                                # a window; left.windows lists them, to save a session
    right.attach(page)                               # into the other strip; left.attach(page) puts it back in its old place
    app.on_close = left.may_close_windows            # when the program has a Quit of its own; see below

The window has a bar with the title above the document. Drag that bar over the strip of these tabs, or of others with the
same ``group``, and a line shows where the tab will land. "Dock back", or a double click on the bar, returns it to the tabs it
came from. Escape cancels a drag and everything is as before. ``on_detached(tabs, page)`` is called when a document has left the
strip and ``on_attached(tabs, page)`` when it has come into one; a tab dragged from strip to strip causes both.

Who owns what: the tabs a document was last in own its title, its mark and its question ``on_close``, also while it is a
window. ``pages`` holds the documents in the strip, ``windows`` those outside, ``documents`` both. Each floating document has a
``_Window``, the drag in progress is one ``_Drag`` in the tabs it started from, and the main window has one ``_CloseGuard``, as has
every window above it.

The windows go with the main window: they hide while it is minimised, and its close button first asks ``on_close`` about each
of them; one refusal keeps everything open. When the main window was made inside another window, that one asks too, because it
takes the main window along. The guard wraps the close handler that a window has when the first document leaves. A program that destroys the main window itself, or sets a close handler later, calls ``may_close_windows``.

How it works, and its limits. The document is the same widget all the time: ``wm manage`` turns its frame into a window, as in
``docking``, which also supplies the correction of the binding tags that keeps the program's shortcuts working. Hence:

- Only a ``tk.Frame`` or a ``tk.LabelFrame`` can become a window. Tk refuses every other kind, a ``ttk.Frame`` too. Such a document
  stays in its strip: a drag only sorts it, the menu entry is grey, ``can_detach`` is False and ``detach`` is a ``ValueError``.
  The same happens where the platform itself refuses.
- Tk never gives a widget another parent, and shows it only inside its parent. A document can therefore move to other tabs only
  when its parent also holds those tabs, which means tabs in the same window and a document made with
  ``tabs.page_master`` as its master (``open_document`` does that when there is a ``group``). For other tabs no line shows, the
  document stays a window, and ``attach`` is a ``ValueError``. Tabs with a ``group`` do not belong in a dock panel that floats.
- The bar is a child of the document while it floats. A document laid out with ``pack`` gets it packed on top. In one with ``grid``
  or ``place`` the frame's ``pady`` makes the room, and Tk adds that at the lower edge as well.
- A binding on the document itself also hears its children while it is a window, as with any window.
- Tried on X11, with and without a window manager. Not tried on Windows and macOS.
"""

from __future__ import annotations

import contextlib
import time
import tkinter as tk
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from tkinter import ttk
from typing import Any

from . import ctl as ctl
from . import docking as docking
from . import icons as icons
from . import look as look
from . import overlay as overlay
from . import paint as paint
from .navigation import MenuItem, PopupMenu, Stepper
from .settings import clamp_window
from .tooltip import Tooltip, bubble
from .window import MODIFIED_MARK

DRAG_DISTANCE = 4
TEAR_DISTANCE = 24  # design pixels above or below the strip where a tab comes loose
WINDOW_BAR = 32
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


@dataclass(frozen=True)
class TornOff:
    """A document in a window of its own, as ``DocumentTabs.windows`` lists it. ``place`` is left, top, width and height
    on the screen; ``detach(page, place)`` takes it back."""

    page: tk.Widget
    text: str
    modified: bool
    place: docking.Box


@dataclass(eq=False)
class _Document:
    """What the tabs know about a document, in the strip or out of it."""

    text: str
    closable: bool
    modified: bool = False
    asking: bool = False  # its on_close is running
    place: docking.Box | None = None  # of its window, the last time
    bindings: list[tuple[str, str]] = field(default_factory=list)

    @property
    def title(self) -> str:
        return (MODIFIED_MARK if self.modified else "") + self.text


@dataclass(eq=False)
class _Drag:
    """The tab, or the window of a document, that the pointer is moving."""

    page: tk.Widget
    start: tuple[int, int]
    order: list[tk.Widget]  # the tabs before
    first: int  # the first tab in sight before
    window: docking.Box | None = None  # where the window was; None for a tab
    at: tuple[int, int] = (0, 0)
    moved: bool = False
    out: bool = False  # a tab that has left the strip
    target: tuple[DocumentTabs, int] | None = None  # the strip under the pointer, and the place in it
    chip: tk.Toplevel | None = None
    keys: tuple[str, tuple[str, ...]] | None = None  # the widget with the keyboard and its binding tags


class _WindowBar(ctl.Control):
    """The bar above a document in a window of its own: its title, to drag, and the button that docks it."""

    default_size = (160, WINDOW_BAR)
    focusable = False  # the button takes the keyboard

    def __init__(self, page: tk.Widget, tabs: DocumentTabs) -> None:
        self.page, self.tabs = page, tabs
        self.lit = True  # the keyboard is in this window
        super().__init__(page)
        self.button = overlay.FlatButton(self, text="Dock back", command=lambda: tabs.attach(page), kind="soft", size=24)
        self.button.place(relx=1, rely=0.5, x=-self.px(4), anchor="e")
        self.listen("<ButtonPress-1>", lambda event: tabs._press_window(event, page))
        self.listen("<B1-Motion>", lambda event: tabs._motion(event, page))
        self.listen("<ButtonRelease-1>", lambda _event: tabs._release())
        self.listen("<Double-ButtonPress-1>", lambda _event: tabs.attach(page))

    def look_at_focus(self) -> None:
        lit = docking._inside(str(self.tk.call("focus", "-displayof", self)), self.page)
        if lit != self.lit:
            self.lit = lit
            self.invalidate()

    def backdrop(self) -> str:
        palette = look.colours(self)
        if paint.shape_of(self).name == "win95":
            return overlay.title_colours(self, palette, self.lit)[0]
        return palette["window" if self.classic else "surface_alt"]

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        font = self.font(0.95, "bold")
        left, right = self.px(12), width - self.button.winfo_reqwidth() - self.px(16)
        text = ctl.fit_text(font, self.tabs._documents[self.page].title or "Untitled", right - left)
        ink = palette["text" if self.lit else "text_muted"]
        if self.classic:
            fill, ink = overlay.title_colours(self, palette, self.lit)
            if text and paint.shape_of(self).name == "beos":
                self.round_rect(0, self.px(3), left + font.measure(text) + self.px(12), height + self.px(4), self.px(6), fill=fill, corners="top", relief="raised")
        else:
            self.create_rectangle(0, height - self.px(1), width, height, width=0, fill=palette["border"])
        self.create_text(left, height / 2, text=text, anchor="w", font=font, fill=ink)


class _Window(tk.Wm):
    """The window of one document. The document's own frame is the window; this holds what comes and goes with it."""

    def __init__(self, tabs: DocumentTabs, page: tk.Widget, place: docking.Box, order: list[tk.Widget]) -> None:
        """A ``TclError``, with nothing changed, when Tk cannot make this widget a window."""
        self.tk, self._w = page.tk, str(page)
        self.tabs, self.page = tabs, page
        self.index = index = order.index(page)
        self.before, self.after = set(order[:index]), set(order[index + 1:])  # the documents left and right of it when it left
        self.main = _main_window(tabs)
        self.tk.call("wm", "manage", page)
        self.wm_withdraw()  # its geometry counts only for a window that is not on the screen yet
        self.bar = _WindowBar(page, tabs)
        self.pady: Any = None
        self._put_bar()
        self._command = tabs._root().register(self._close_pressed)
        self.wm_protocol("WM_DELETE_WINDOW", self._command)
        self.show_title()
        self.fold(False)
        self.put(place)
        self.retag(True)
        self._bindings = [(sequence, page.bind(sequence, lambda _event: look.later(self.bar, self.bar.look_at_focus), add="+"))
                          for sequence in ("<FocusIn>", "<FocusOut>")]
        if self.main.winfo_ismapped():
            self.wm_transient(self.main)  # type: ignore[call-overload]
            self.wm_deiconify()
        else:  # in this order Tk keeps it hidden, and shows it together with the main window
            self.wm_deiconify()
            self.wm_transient(self.main)  # type: ignore[call-overload]

    def _put_bar(self) -> None:
        packed = self.page.pack_slaves()
        if packed:
            self.bar.pack(side="top", fill="x", before=packed[0])
            return
        self.pady = self.page.cget("pady")
        high = self.bar.winfo_reqheight()
        self.page.configure(pady=self.page.winfo_pixels(self.pady) + high)  # type: ignore[call-arg]
        if isinstance(self.page, tk.LabelFrame):  # its label stays above the bar
            self.bar.place(x=0, y=-high, relwidth=1, height=high)
        else:
            self.bar.place(x=0, y=0, relwidth=1, height=high, bordermode="outside")

    def _close_pressed(self) -> None:
        """Every window has a close button: a document that cannot be closed goes back to its tabs."""
        if self.tabs._documents[self.page].closable:
            self.tabs.close(self.page)
        else:
            self.tabs.attach(self.page)

    def show_title(self) -> None:
        self.wm_title(self.tabs._documents[self.page].title or "Untitled")
        self.bar.invalidate()

    def retag(self, floating: bool) -> None:
        """The main window among the binding tags of everything inside: what ``DockArea`` does for a panel."""
        owner: Any = _TagOwner(self.tk, self.main)
        docking.DockArea._retag(owner, self.page, floating)  # type: ignore[arg-type]

    def put(self, place: docking.Box) -> None:
        left, top, width, height = place
        self.wm_geometry(f"{width}x{height}+{left}+{top}")

    def fold(self, folded: bool) -> None:
        """Whether it may be as low as its bar, which it is while it is dragged over a strip."""
        least = (1, 1) if folded else (look.px(self.page, 200), look.px(self.page, WINDOW_BAR + 48))
        self.tk.call("wm", "minsize", self.page, *least)

    def box(self) -> docking.Box | None:
        """Its place on the screen, also in the middle of a drag; None before it was shown."""
        drag = self.tabs._drag
        if drag is not None and drag.page is self.page and drag.window is not None:
            return drag.window
        return docking._window_box(self)

    def slot(self, order: list[tk.Widget]) -> int:
        """The place in ``order`` with the fewest documents on the wrong side: the old one, also when others left or moved.
        Of equal places the one nearest to its old number."""
        wrong = [sum(page in self.before for page in order)]
        for page in order:
            wrong.append(wrong[-1] + (page in self.after) - (page in self.before))
        return min(range(len(wrong)), key=lambda place: (wrong[place], abs(place - self.index)))

    def bring_forward(self) -> None:
        if self.main.winfo_ismapped():  # else it comes back with the main window
            self.wm_deiconify()
            self.page.lift()

    def leave(self) -> None:
        """Make the document a plain frame again, without a place."""
        if docking._inside(str(self.tk.call("focus", "-displayof", self.page)), self.page):
            self.main.focus_force()  # the keyboard would go with the window
        self.tk.call("wm", "forget", self.page)
        self.retag(False)
        for sequence, identifier in self._bindings:
            look.unbind(self.page, sequence, identifier)
        self.bar.destroy()
        if self.pady is not None:
            self.page.configure(pady=self.pady)  # type: ignore[call-arg]
        self.forget()

    def forget(self) -> None:
        look.drop_commands(self.main, [self._command])


@dataclass
class _TagOwner:
    """The two attributes that ``DockArea._retag`` reads."""

    tk: Any
    _top: tk.Misc


class _CloseGuard:
    """Asks about the documents in windows of their own when their main window, or a window above that, is to close, then lets
    the window do what it did before."""

    def __init__(self, main: Any) -> None:
        self.main = main
        self.busy = self.passed = False
        self.before = str(main.wm_protocol("WM_DELETE_WINDOW"))
        main.wm_protocol("WM_DELETE_WINDOW", self.close)

    @classmethod
    def watch(cls, main: tk.Misc) -> None:
        if "_tkraft_close_guard" not in main.__dict__:
            main.__dict__["_tkraft_close_guard"] = cls(main)

    def ask(self) -> bool:
        """Whether every document that would go with this window agrees. The first refusal ends it."""
        guards = [above.__dict__.get("_tkraft_close_guard") for above in _windows_up(self.main)]
        if any(guard is not None and guard.passed for guard in guards):
            return True  # asked a moment ago, by the close button of this window or of one above it
        concerned = [(tabs, page, window) for tabs in _all_tabs(self.main) for page, window in tabs._windows.items()
                     if self.main in _windows_up(window.main)]
        if any(tabs._documents[page].asking for tabs, page, _window in concerned):
            return False  # a question is open: do not start again with the first document
        for tabs, page, window in concerned:
            if page in tabs._windows:  # an earlier answer may have closed it
                window.bring_forward()
                if not tabs._may_close(page):
                    return False
        return True

    def close(self) -> None:
        if self.busy:
            return  # a second click while a question is open
        self.busy = True
        try:
            if not self.ask() or not look.alive(self.main):
                return
            self.passed = True
            if self.before:
                self.main.tk.eval(self.before)
            else:
                self.main.destroy()
        finally:
            self.busy = self.passed = False


def _all_tabs(widget: tk.Misc) -> list[DocumentTabs]:
    """Every ``DocumentTabs`` of the application, in the order they were made."""
    found: list[DocumentTabs] = widget._root().__dict__.setdefault("_tkraft_document_tabs", [])
    return found


def _main_window(widget: tk.Misc) -> Any:
    """The window a widget belongs to, passing by a dock panel that floats: that one can turn into a frame again."""
    top = widget.winfo_toplevel()
    while not isinstance(top, (tk.Tk, tk.Toplevel)):
        top = top.master.winfo_toplevel()  # type: ignore[attr-defined]
    return top


def _windows_up(main: tk.Misc) -> list[tk.Misc]:
    """A main window and those it was made in, up to the root: Tk destroys it together with any of them."""
    found = [main]
    while found[-1].master is not None:
        found.append(_main_window(found[-1].master))
    return found


def _check_place(place: Any) -> docking.Box:
    if not isinstance(place, (tuple, list)) or len(place) != 4 or any(isinstance(part, bool) or not isinstance(part, int) for part in place) \
            or place[2] < 1 or place[3] < 1:
        raise ValueError(f"place must be left, top, width and height in pixels, not {place!r}")
    return place[0], place[1], place[2], place[3]


class DocumentTabs(tk.Frame):
    """Document tabs with close buttons, drag to reorder and a scrolling strip. The selected tab has the colour of its
    page, so the two are one surface. ``tear_off=False`` takes the drag out of the strip and the menu of a tab away from the
    user; ``detach`` still works. Tabs with the same ``group`` take documents from each other."""

    ARROW_WIDTH = 26

    def __init__(self, master: tk.Misc, tab_height: int = 38, theme: Any = None, group: str = "", tear_off: bool = True, **options: Any) -> None:
        if not isinstance(group, str):
            raise TypeError(f"group must be a string, not {group!r}")
        super().__init__(master, **options)
        self.group, self.tear_off = group, bool(tear_off)
        self._ground = overlay.Ground(self, chosen="background" in options or "bg" in options, repaint=self._restyle)
        self.theme = theme
        self.pages: list[tk.Widget] = []
        self.current: tk.Widget | None = None
        self.on_changed: Callable[[DocumentTabs, tk.Widget | None], None] | None = None
        self.on_close: Callable[[tk.Widget], Any] | None = None
        self.on_detached: Callable[[DocumentTabs, tk.Widget], None] | None = None
        self.on_attached: Callable[[DocumentTabs, tk.Widget], None] | None = None
        self._tabs: dict[tk.Widget, tk.Frame] = {}
        self._documents: dict[tk.Widget, _Document] = {}
        self._windows: dict[tk.Widget, _Window] = {}
        self._first = 0
        self._drag: _Drag | None = None
        self._mark: tk.Frame | None = None  # the line that shows where a dragged tab will land
        self._keys_tag = f"TkraftTabs{id(self)}"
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
        system = self.tk.call("tk", "windowingsystem")
        self._middle, self._right = (3, 2) if system == "aqua" else (2, 3)
        self.context = PopupMenu(self.tabs)
        for key in ("<Shift-F10>", "<Menu>") if system == "x11" else ("<Shift-F10>",):
            self.tabs.bind(key, lambda _event: self._menu_by_key())
        # The keys go to this tag first during a drag: the keyboard stays where it is and Escape still reaches the drag.
        self._escape = self.bind_class(self._keys_tag, "<Escape>", lambda _event: (self._cancel_drag(), "break")[1])
        _all_tabs(self).append(self)
        self.bind("<Destroy>", self._gone, add="+")
        look.follow(self, self._restyle)
        self._restyle()

    # -- pages -----------------------------------------------------------------------------

    def add(self, page: tk.Widget, text: str = "", closable: bool = True) -> None:
        if self._owner_of(page) is not None:
            raise ValueError(f"{page} is already a document of these tabs, or of others")
        if not self._can_hold(page):
            raise ValueError("a document must be created with its tabs as its master, or with tabs.page_master")
        self._adopt(page, _Document(text, closable))
        self._insert(page, len(self.pages))

    def _adopt(self, page: tk.Widget, document: _Document) -> None:
        """Become the owner of a document."""
        def mapped(event: tk.Event) -> None:
            if event.widget is page:
                self._ground.paint()
                self._paint_tab(page)

        self._documents[page] = document
        self._ground.parts.append(page)
        document.bindings = [("<Map>", page.bind("<Map>", mapped, add="+")),
                             ("<Destroy>", page.bind("<Destroy>", lambda event: self._page_gone(page) if event.widget is page else None, add="+"))]

    def _disown(self, page: tk.Widget) -> _Document:
        document = self._documents.pop(page)
        for sequence, identifier in document.bindings:
            look.unbind(page, sequence, identifier)
        self._ground.parts = [part for part in self._ground.parts if part is not page]
        return document

    def _insert(self, page: tk.Widget, index: int) -> None:
        page.place_forget()
        self.pages.insert(max(0, min(index, len(self.pages))), page)
        self._tabs[page] = self._make_tab(page)
        self.select(page)

    def _take_tab(self, page: tk.Widget) -> tuple[int, bool]:
        """Take the tab out of the strip: where it was, and whether it was the selected one."""
        index, was_current = self.pages.index(page), page is self.current
        self.pages.remove(page)
        self._tabs.pop(page).destroy()
        if self._over is page:
            self._over = None
        if was_current:
            self.current = None
        return index, was_current

    def _select_after(self, index: int, was_current: bool) -> None:
        """A neighbour takes the place of the selected tab that left."""
        if was_current and self.pages:
            self.select(self.pages[min(index, len(self.pages) - 1)])
        elif was_current and self.on_changed is not None:
            self.on_changed(self, None)
        self._layout_later()

    def open_document(
        self, factory: Callable[..., tk.Widget], text: str = "", closable: bool = True, **options: Any
    ) -> tk.Widget:
        """Create a document with ``factory(master, **options)`` (a frame class) and show it. The master is ``page_master``:
        these tabs, or their window when there is a ``group``."""
        page = factory(self.page_master, **options)
        self.add(page, text, closable)
        return page

    def text(self, page: tk.Widget) -> str:
        return self._documents[page].text

    def set_text(self, page: tk.Widget, text: str) -> None:
        self._documents[page].text = text
        self._show_title(page)

    def modified(self, page: tk.Widget) -> bool:
        return self._documents[page].modified

    def set_modified(self, page: tk.Widget, modified: Any) -> None:
        """Mark a document with unsaved work: an asterisk before its title, on the tab and on its window."""
        self._documents[page].modified = bool(modified)
        self._show_title(page)

    def _show_title(self, page: tk.Widget) -> None:
        if page in self._windows:
            self._windows[page].show_title()
        else:
            self._label_of(page).configure(text=self._short(self._documents[page].title))
            self._layout_later()

    def _short(self, text: str) -> str:
        return ctl.fit_text(look.font(self), text, look.px(self, TAB_WIDTH))

    def index(self, page: tk.Widget | None = None) -> int:
        target = self.current if page is None else page
        return self.pages.index(target) if target in self.pages else -1

    def select(self, page: tk.Widget | int) -> None:
        """Show a document; one in a window of its own comes to the front."""
        target = self.pages[page] if isinstance(page, int) else page
        if target in self._windows:
            self._windows[target].bring_forward()
            self._give_keyboard(target, "")
            return
        if target not in self.pages:
            raise ValueError(f"{target} is not a document of these tabs")
        if target is self.current:
            self._layout_later()
            return
        if self.current is not None:
            self.current.place_forget()
        self.current = target
        target.place(in_=self.body, x=0, y=0, relwidth=1, relheight=1)
        beside: tk.Misc = self  # above the part of the window that holds the tabs, and below what lies over that
        while beside is not target.master and beside.master is not target.master:
            beside = beside.master  # type: ignore[assignment]
        target.lift(*(() if beside is target.master else (beside,)))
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
        if page not in self._documents:
            raise ValueError(f"{page} is not a document of these tabs")
        if not self._may_close(page):
            return False
        if page not in self._documents:
            return True  # on_close did it
        self._end_drag_of(page)
        if page in self._windows:
            self._windows.pop(page).leave()
            self._disown(page)
            page.destroy()
            return True
        index, was_current = self._take_tab(page)
        self._disown(page)
        page.destroy()
        self._select_after(index, was_current)
        return True

    def _may_close(self, page: tk.Widget) -> bool:
        """Ask ``on_close``. While its question is open, a second request for the same document is refused."""
        if self.on_close is None:
            return True
        document = self._documents[page]
        if document.asking:
            return False
        document.asking = True
        try:
            return self.on_close(page) is not False
        finally:
            document.asking = False

    # -- windows of their own --------------------------------------------------------------

    @property
    def page_master(self) -> tk.Misc:
        """The master for a new document: these tabs, or with a ``group`` their window, so that other tabs can take it."""
        return self.winfo_toplevel() if self.group else self

    @property
    def windows(self) -> list[TornOff]:
        """The documents in windows of their own, in the order they left. A program can save this with its session."""
        found = []
        for page, window in self._windows.items():
            document = self._documents[page]
            document.place = window.box() or document.place
            assert document.place is not None  # detach gave it one
            found.append(TornOff(page, document.text, document.modified, document.place))
        return found

    @property
    def documents(self) -> list[tk.Widget]:
        """All documents: those in the strip, then those in windows."""
        return [*self.pages, *self._windows]

    def _order(self) -> list[tk.Widget]:
        """The documents in the strip, with those in windows where they would return."""
        order = list(self.pages)
        for page, window in self._windows.items():
            order.insert(window.slot(order), page)
        return order

    def can_detach(self, page: tk.Widget) -> bool:
        """Whether Tk can make this document a window: a classic frame, not a ttk one or another widget."""
        return isinstance(page, (tk.Frame, tk.LabelFrame))

    def may_close_windows(self) -> bool:
        """Ask ``on_close`` about every document in a window of this main window, or of one made inside it, as its close button
        does. For the program's own Quit; it does not ask twice when the close button has asked already."""
        main = _main_window(self)
        _CloseGuard.watch(main)
        guard: _CloseGuard = main.__dict__["_tkraft_close_guard"]
        return guard.ask()

    def detach(self, page: tk.Widget, place: Sequence[int] | None = None) -> None:
        """Give a document a window of its own, at ``place`` (left, top, width, height) or where its window was before.
        One that has a window moves to ``place`` and comes to the front."""
        path = self._make_window(page, place)
        if path is not None:
            self._after_leaving(page, path)

    def _make_window(self, page: tk.Widget, place: Sequence[int] | None) -> str | None:
        """The part of ``detach`` that can be refused, with a ``ValueError``; it runs no code of the program. Returns the widget
        with the keyboard before, for ``_after_leaving``, or None for a document that has a window already."""
        box = None if place is None else clamp_window(*_check_place(place), self._screen())
        if page not in self._documents:
            raise ValueError(f"{page} is not a document of these tabs")
        if page in self._windows:
            self._end_drag_of(page)
            if box is not None:
                self._windows[page].put(box)
            self._windows[page].bring_forward()
            return None
        if not self.can_detach(page):
            raise ValueError(f"{page} cannot become a window: Tk can do that with a tk.Frame or a tk.LabelFrame, not with a {type(page).__name__}")
        self._end_drag()
        document, path = self._documents[page], self._focus_path()
        box = box or document.place or self._first_place()
        try:
            window = _Window(self, page, box, self._order())
        except tk.TclError as error:
            raise ValueError(f"{page} cannot become a window here: {error}") from error
        document.place = box
        self._windows[page] = window
        for main in _windows_up(window.main):
            _CloseGuard.watch(main)
        return path

    def _after_leaving(self, page: tk.Widget, path: str) -> None:
        """The strip without the tab, the keyboard, and the callbacks of the program."""
        main = self._windows[page].main
        self._select_after(*self._take_tab(page))
        if path and main.winfo_ismapped():
            self._give_keyboard(page, path)
        if self.on_detached is not None:
            self.on_detached(self, page)

    def attach(self, page: tk.Widget, index: int | None = None) -> None:
        """Put a document into this strip: one of these tabs or of others with the same ``group``, from a window or from a
        strip. Without ``index`` it goes back where it was, or to the end when it was not in these tabs."""
        if index is not None and (isinstance(index, bool) or not isinstance(index, int)):
            raise TypeError(f"index must be a whole number or None, not {index!r}")
        owner = self._owner_of(page)
        if owner is None:
            raise ValueError(f"{page} is not a document of any tabs; add it first")
        if owner is self and page in self.pages:
            if index is not None:
                self.move(page, index)
            self.select(page)
            return
        if owner is not self and not self._same_group(owner):
            raise ValueError(f"{page} belongs to tabs of another group ({owner.group!r}, not {self.group!r})")
        if not self._can_hold(page):
            raise ValueError(f"{page} cannot move to these tabs: Tk shows a widget only inside its master. Create documents with tabs.page_master, "
                             "and use tabs in the same window")
        owner._end_drag_of(page)
        path = owner._focus_path()
        inside = docking._inside(path, page)
        left: tuple[int, bool] | None = None
        if page in owner._windows:
            owner._documents[page].place = owner._windows[page].box() or owner._documents[page].place
            window = owner._windows.pop(page)
            window.leave()
            index = (window.slot(self.pages) if owner is self else len(self.pages)) if index is None else index
        else:
            left = owner._take_tab(page)
            page.place_forget()
        if owner is not self:
            self._adopt(page, owner._disown(page))
        if left is not None:  # straight from strip to strip
            owner._select_after(*left)
            if owner.on_detached is not None:
                owner.on_detached(owner, page)
        self._insert(page, len(self.pages) if index is None else index)
        if inside:
            self._give_keyboard(page, path)
        if self.on_attached is not None:
            self.on_attached(self, page)

    def _owner_of(self, page: Any) -> DocumentTabs | None:
        return next((tabs for tabs in _all_tabs(self) if page in tabs._documents), None)

    def _same_group(self, other: DocumentTabs) -> bool:
        return bool(self.group) and self.group == other.group

    def _can_hold(self, page: tk.Misc) -> bool:
        """Whether the master of a page is these tabs, or something around them in the same window."""
        around: tk.Misc | None = self
        while around is not None and around is not page.master:
            around = None if around is self.winfo_toplevel() else around.master
        return around is not None

    def _screen(self) -> docking.Box:
        return docking.DockArea._screen(self)  # type: ignore[arg-type]

    def _first_place(self) -> docking.Box:
        """Near the tabs and as large as a document in them."""
        shift, bar = look.px(self, 32), look.px(self, WINDOW_BAR)
        wide, high = self.body.winfo_width(), self.body.winfo_height()
        if wide <= 1 or high <= 1:  # the tabs were not laid out yet
            wide, high = look.px(self, 480), look.px(self, 320)
        return clamp_window(self.body.winfo_rootx() + shift, self.body.winfo_rooty() + shift, max(wide, look.px(self, 200)), max(high, look.px(self, 48)) + bar,
                            self._screen())

    def _focus_path(self) -> str:
        """The widget with the keyboard; empty when another program has it."""
        return str(self.tk.call("focus", "-displayof", self))

    def _give_keyboard(self, page: tk.Widget, path: str) -> None:
        """To the widget in the document that had it, else to the first that takes it."""
        exists = path and self.tk.getboolean(self.tk.call("winfo", "exists", path))
        if not exists or not docking._inside(path, page):
            page.update_idletasks()  # what is not on the screen yet is no candidate
            if not look.alive(page):
                return
            path = str(self.tk.call("tk_focusNext", page))
        self.tk.call("focus", "-force", path if docking._inside(path, page) else page)

    def _page_gone(self, page: tk.Widget) -> None:
        """The program destroyed a document, or it went with the tabs."""
        self._end_drag_of(page)
        window = self._windows.pop(page, None)
        if window is not None:
            window.forget()
        elif page in self.pages:
            index, was_current = self._take_tab(page)
            # Later: when the tabs themselves are on their way out, their pages go first, and that is no change of document.
            look.later(self, lambda: self._select_after(index, was_current and self.current is None))
        self._documents.pop(page, None)  # its bindings go with the widget
        self._ground.parts = [part for part in self._ground.parts if part is not page]

    def _gone(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        with contextlib.suppress(tk.TclError):
            self._end_drag()
        everyone = _all_tabs(self)
        if self in everyone:
            everyone.remove(self)
        for page in self.documents:  # those that are no children of the tabs
            if page.master is not self and look.alive(page):
                page.destroy()
        self.unbind_class(self._keys_tag, "<Escape>")
        look.drop_commands(self, [self._escape])

    def _open_menu(self, page: tk.Widget, x: int, y: int) -> None:
        if not self.tear_off:
            return
        items: list[Any] = [MenuItem("Move to new window", lambda: self._tear(page), enabled=self.can_detach(page))]
        others = [tabs for tabs in _all_tabs(self) if tabs is not self and self._same_group(tabs) and tabs._can_hold(page)]
        if others:
            after = [tabs for tabs in others if _all_tabs(self).index(tabs) > _all_tabs(self).index(self)]
            items.append(MenuItem("Move to next tab strip", lambda: (after or others)[0].attach(page)))
        items += ["-", MenuItem("Close", lambda: self.close(page), enabled=self._documents[page].closable)]
        self.context.items = items
        self.context.open_at(x, y)

    def _menu_by_key(self) -> str:
        if self.current is not None and self.tear_off:
            tab = self._tabs[self.current]
            self._open_menu(self.current, tab.winfo_rootx() + look.px(self, 12), tab.winfo_rooty() + tab.winfo_height())
            self.context.move(1)
        return "break"

    def _tear(self, page: tk.Widget, place: docking.Box | None = None) -> None:
        """``detach`` for the user: where the platform cannot do it the tab stays, with a sound."""
        try:
            path = self._make_window(page, place)
        except ValueError:
            self.bell()
            return
        if path is not None:  # outside the try: an error in a callback of the program is reported
            self._after_leaving(page, path)

    # -- the keyboard ----------------------------------------------------------------------

    def _step(self, step: int) -> None:
        index = self.index() + step
        if self.current is not None and 0 <= index < len(self.pages):
            self.select(index)

    def _close_current(self) -> None:
        if self.current is not None and self._documents[self.current].closable:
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
        label = tk.Label(tab, text=self._short(self._documents[page].title), font=look.font(self), padx=0, pady=0, borderwidth=0)
        closable = self._documents[page].closable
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
            part.bind(f"<Button-{self._right}>", lambda event: self._open_menu(page, event.x_root, event.y_root))
            if closable:
                part.bind(f"<Button-{self._middle}>", lambda _event: self.close(page))
        tab.bind("<Enter>", lambda _event: self._set_over(page), add="+")
        tab.bind("<Leave>", lambda event: self._left_tab(event, page), add="+")
        Tooltip(label, lambda: self._whole_title(page, str(label.cget("text"))))
        return tab

    def _whole_title(self, page: tk.Widget, shown: str) -> str:
        """The title when the tab shows only a part of it."""
        title = self._documents[page].title if page in self._documents else ""
        return title if title != shown else ""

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
        if self._mark is not None:
            self._mark.configure(background=look.style_colour(self, "focus", palette["accent"]))

    def _list_documents(self) -> None:
        """The menu of every document, also of those whose tab is out of sight."""
        if self.menu.is_open:
            self.menu.close()
            return
        self.menu.items = [MenuItem(self._short(self._documents[page].title) or "Untitled", lambda page=page: self.select(page), checked=page is self.current)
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
        used, shown = 0, []
        for page in self.pages[self._first:]:
            if overflow and used + widths[page] > available and used > 0:
                break
            shown.append(self._tabs[page])
            used += widths[page]
        for tab in self._tabs.values():
            if tab not in shown:
                tab.pack_forget()
        # A tab that stays is not unmapped: X11 ends the grab of a pressed button when its window goes, and the drag with it.
        for before, tab in zip([None, *shown], shown):
            first = next(iter(self.tabs.pack_slaves()), None)
            if before is not None:
                tab.pack(side="left", fill="y", after=before)
            elif first is None or first is tab:
                tab.pack(side="left", fill="y")
            else:
                tab.pack(side="left", fill="y", before=first)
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

    # -- dragging a tab, or the window of a document ---------------------------------------

    def _press(self, event: tk.Event, page: tk.Widget) -> None:
        self._end_drag()
        self.select(page)
        if page in self.pages:  # on_changed may have closed it
            self._drag = _Drag(page, (event.x_root, event.y_root), list(self.pages), self._first)

    def _press_window(self, event: tk.Event, page: tk.Widget) -> None:
        self._end_drag()
        box = self._windows[page].box()
        if box is not None:
            self._drag = _Drag(page, (event.x_root, event.y_root), [], self._first, window=box)

    def _motion(self, event: tk.Event, page: tk.Widget) -> None:
        drag = self._drag
        if drag is None or drag.page is not page:
            return
        x, y = drag.at = event.x_root, event.y_root
        out = drag.window is not None or self._is_out(page, y)
        target = self._landing(drag, x, y) if drag.window is not None or self._tears(page) else None
        if not drag.moved:
            far = abs(x - drag.start[0]) if drag.window is None else max(abs(x - drag.start[0]), abs(y - drag.start[1]))
            if far < DRAG_DISTANCE and not (out and drag.window is None):
                return
            self._begin_drag(drag)
        drag.out = out or target is not None
        self._aim(drag, target)
        if drag.window is not None:
            self._move_window(drag, x, y)
        elif drag.out:
            self._move_chip(drag, x, y)
        else:
            if drag.chip is not None:
                drag.chip.withdraw()
            self._sort(page, x)

    def _tears(self, page: tk.Widget) -> bool:
        return self.tear_off and self.can_detach(page)

    def _is_out(self, page: tk.Widget, y: int) -> bool:
        """Whether the pointer is far enough above or below the strip to take the tab along."""
        top, far = self.strip.winfo_rooty(), look.px(self, TEAR_DISTANCE)
        return self._tears(page) and not top - far <= y < top + self.strip.winfo_height() + far

    def _sort(self, page: tk.Widget, pointer: int) -> None:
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

    def _begin_drag(self, drag: _Drag) -> None:
        drag.moved = True
        path = self._focus_path()
        if not path:
            catcher = self.tabs if drag.window is None else self._windows[drag.page].bar.button
            catcher.focus_force()
            path = str(catcher)
        tags = tuple(str(tag) for tag in self.tk.splitlist(self.tk.call("bindtags", path)))
        drag.keys = path, tags
        self.tk.call("bindtags", path, (self._keys_tag, *tags))
        if drag.window is not None:
            self._windows[drag.page].fold(True)

    def _strips(self, drag: _Drag) -> Iterator[DocumentTabs]:
        """The tabs that can take what is dragged."""
        for tabs in _all_tabs(self):
            if (tabs is not self and self._same_group(tabs) or tabs is self and drag.window is not None) and tabs._can_hold(drag.page):
                yield tabs

    def _landing(self, drag: _Drag, x: int, y: int) -> tuple[DocumentTabs, int] | None:
        """The strip under the pointer, and the place in it."""
        for tabs in self._strips(drag):
            strip = tabs.strip
            box = strip.winfo_rootx(), strip.winfo_rooty(), strip.winfo_width(), strip.winfo_height()
            if strip.winfo_viewable() and docking._holds(box, x, y):
                over = str(self.tk.call("winfo", "containing", x, y))
                top = str(self.tk.call("winfo", "toplevel", over)) if over else ""
                if top in ("", str(strip.winfo_toplevel()), str(drag.page), str(drag.chip)):  # else another window lies over the strip
                    return tabs, tabs._index_at(x)
        return None

    def _index_at(self, x: int) -> int:
        shown = [page for page in self.pages if self._tabs[page].winfo_manager()]
        for page in shown:
            tab = self._tabs[page]
            if x < tab.winfo_rootx() + tab.winfo_width() // 2:
                return self.pages.index(page)
        return self.pages.index(shown[-1]) + 1 if shown else 0

    def _aim(self, drag: _Drag, target: tuple[DocumentTabs, int] | None) -> None:
        """Move the line that shows where the tab will land."""
        if drag.target is not None and (target is None or target[0] is not drag.target[0]):
            drag.target[0]._show_mark(None)
        drag.target = target
        if target is not None:
            target[0]._show_mark(target[1])

    def _show_mark(self, index: int | None) -> None:
        if index is None:
            if self._mark is not None and look.alive(self._mark):
                self._mark.destroy()
            self._mark = None
            return
        if self._mark is None:
            self._mark = tk.Frame(self.tabs, borderwidth=0, background=look.style_colour(self, "focus", look.colours(self)["accent"]))
        thick, x = look.px(self, 3), 0
        if self.pages:
            tab = self._tabs[self.pages[min(index, len(self.pages) - 1)]]
            if index < len(self.pages) and tab.winfo_manager():
                x = tab.winfo_x() - thick // 2
            else:
                x = max(one.winfo_x() + one.winfo_width() for one in self._tabs.values() if one.winfo_manager()) - thick // 2
        self._mark.place(x=max(0, min(x, self.tabs.winfo_width() - thick)), y=0, width=thick, relheight=1)
        self._mark.lift()

    def _move_chip(self, drag: _Drag, x: int, y: int) -> None:
        """A small label with the title goes with the pointer: the tab itself stays until it is dropped."""
        if drag.chip is None:
            drag.chip = bubble(self, self._short(self._documents[drag.page].title) or "Untitled")
        drag.chip.wm_geometry(f"+{x + look.px(self, 14)}+{y + look.px(self, 16)}")
        drag.chip.wm_deiconify()

    def _move_window(self, drag: _Drag, x: int, y: int) -> None:
        """The window goes with the pointer. Over a strip it folds to its bar beside the pointer, or it would hide the line."""
        assert drag.window is not None
        left, top, width, height = self._dragged_place(drag)
        if drag.target is not None:
            left, top, height = x + look.px(self, 14), y + look.px(self, 16), look.px(self, WINDOW_BAR)
        self._windows[drag.page].put((left, top, width, height))

    @staticmethod
    def _dragged_place(drag: _Drag) -> docking.Box:
        assert drag.window is not None
        left, top, width, height = drag.window
        return left + drag.at[0] - drag.start[0], top + drag.at[1] - drag.start[1], width, height

    def _release(self) -> None:
        drag = self._drag
        if drag is None:
            return
        target = drag.target if drag.target is not None and look.alive(drag.target[0]) else None
        self._end_drag()
        if not drag.moved:
            return
        if target is not None:
            target[0].attach(drag.page, target[1])
        elif drag.window is not None:
            self._windows[drag.page].put(self._dragged_place(drag))
        elif drag.out:
            size = (self._documents[drag.page].place or self._first_place())[2:]
            self._tear(drag.page, (drag.at[0] - look.px(self, 60), drag.at[1] - look.px(self, WINDOW_BAR) // 2, *size))

    def _cancel_drag(self) -> None:
        """Escape: everything as it was before the drag."""
        drag = self._drag
        if drag is None:
            return
        self._end_drag()
        if drag.window is None and drag.moved:
            self.pages = [page for page in drag.order if page in self.pages] + [page for page in self.pages if page not in drag.order]
            self._first = drag.first
            self._layout()

    def _end_drag_of(self, page: tk.Widget) -> None:
        if self._drag is not None and self._drag.page is page:
            self._end_drag()

    def _end_drag(self) -> None:
        """Take away what a drag shows. A window is where it was before, with its size."""
        drag = self._drag
        if drag is None:
            return
        self._drag = None
        if drag.target is not None and look.alive(drag.target[0]):
            drag.target[0]._show_mark(None)
        if drag.chip is not None and look.alive(drag.chip):
            drag.chip.destroy()
        if drag.keys is not None and self.tk.getboolean(self.tk.call("winfo", "exists", drag.keys[0])):
            self.tk.call("bindtags", *drag.keys)
        if drag.window is not None and drag.moved and drag.page in self._windows and look.alive(drag.page):
            self._windows[drag.page].fold(False)
            self._windows[drag.page].put(drag.window)
