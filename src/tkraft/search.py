"""SearchBox, TagInput and Breadcrumb. Standard library only.

    SearchBox(parent, placeholder="Search", search_on="change", delay=300)   # on_search(text)
    TagInput(parent, tags=["python"], suggestions=["tkinter", "sqlite"])      # on_change(tags)
    Breadcrumb(parent, path=["Home", "Projects", "TKraft"])                    # on_select(index, path)

SearchBox searches when Enter is pressed (``search_on="enter"``) or ``delay`` milliseconds after the user
stops typing (``search_on="change"``); the clear button and Escape empty the box and search for "" at once.
(A ``debounce`` event option on the ``on_search`` handler works as well.) With ``max_recent`` above 0 it also
remembers searches: Down or a click on the magnifier lists them, and ``recent`` reads and sets the list.

TagInput turns text into a chip on Enter or a comma and removes the last chip on Backspace in an empty box;
the cross on a chip removes that chip. Suggestions are offered while the user types.

Breadcrumb draws the path segments as links. When they do not fit the leading ones fold into a "..." menu.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Iterable
from typing import Any

from . import ctl as ctl
from . import fieldbox as fieldbox
from . import icons as icons
from . import look as look
from . import paint as paint

SEARCH_MODES = ("enter", "change")
MAX_TAG = 100
MAX_DELAY = 10000
MAX_RECENT = 100
RECENT_ROWS = 9  # in view at once; a longer list scrolls
CLEAR_RECENT = "Clear recent searches"


class _Chip(look.Backing):
    """The box of a tag. In a classic style it stands out as a small grey button does; a ``Backing`` there lies in."""

    def _draw(self) -> None:
        if self._look is None or not paint.shape_of(self).classic or self.winfo_width() < 4 or self.winfo_height() < 4:
            super()._draw()
            return
        self.configure(background=self._look[3])
        self.delete("all")
        self._pictures = [paint.box(self, self.winfo_width(), self.winfo_height(), look.px(self, self.radius), self._look[0], relief="raised")]
        self.create_image(0, 0, image=self._pictures[0], anchor="nw")


def chip_colours(widget: tk.Misc, palette: dict[str, str], on: bool) -> tuple[str, str]:
    """The fill and the text colour of a tag: tinted in the modern style, a grey button with dark text in a classic one."""
    if not on:
        return palette["window"], palette["text_disabled"]
    return (palette["window"], palette["text"]) if paint.shape_of(widget).classic else (palette["accent_soft"], palette["accent"])


class _Boxed(look.StateOption, look.Watchable, tk.Frame):
    """A bordered frame around an entry: the border takes the accent colour while the entry has the focus."""

    def _setup_box(self, state: str) -> None:
        self._init_watch()
        self._init_state(self._check_state(state))
        self._override: dict[str, str] | None = None
        self.design_size = False
        self._entry_focus = False
        self.backing = look.Backing(self)
        look.follow(self, self.restyle)

    def apply_palette(self, colours: dict[str, str]) -> None:
        self._override = dict(colours)
        self.restyle()

    def use_design_size(self) -> None:
        self.design_size = True
        self.restyle()

    def px(self, value: float) -> int:
        return max(1, round(value * (1 if self.design_size else look.px(self, 100) / 100)))

    def palette(self) -> dict[str, str]:
        return look.colours(self, self._override)

    def _set_entry_focus(self, focused: bool) -> None:
        self._entry_focus = focused
        self.restyle()

    def restyle(self) -> None:
        raise NotImplementedError


class SearchBox(_Boxed):
    """An entry with a magnifier, a clear button and a search event. ``value`` is the text.

    ``max_recent`` is how many searches are remembered (0, the default, for none) and ``recent`` the ones to start
    with, the newest first."""

    on_search: Callable[[str], Any] | None = None

    def __init__(self, master: tk.Misc, value: str = "", placeholder: str = "Search", search_on: str = "enter",
                 delay: int = 300, state: str = "normal", max_recent: int = 0, recent: Iterable[str] = (), **options: Any) -> None:
        if search_on not in SEARCH_MODES:
            raise ValueError(f"search_on must be one of {', '.join(SEARCH_MODES)}, not {search_on!r}")
        self.search_on = search_on
        self.delay = ctl.whole(delay, "delay", 0, MAX_DELAY)
        self.max_recent = ctl.whole(max_recent, "max_recent", 0, MAX_RECENT)
        self._recent = self._checked_recent(recent)
        self._popup: fieldbox.Drop | None = None
        self._list: fieldbox.RowList | None = None
        super().__init__(master, borderwidth=0, takefocus=0, **options)
        self._setup_box(state)
        self._pending: str | None = None
        self.variable = tk.StringVar(self, value=str(value))
        self.icon = tk.Label(self, borderwidth=0)
        self.entry = tk.Entry(self, textvariable=self.variable, relief="flat", borderwidth=0, highlightthickness=0)
        self.clear_button = tk.Label(self, borderwidth=0, cursor="hand2")
        self._hint = look.Hint(self.entry, self.variable, placeholder)
        self.icon.pack(side="left", padx=(self.px(10), self.px(4)), pady=self.px(8))
        self.clear_button.pack(side="right", padx=(self.px(4), self.px(10)))
        self.entry.pack(side="left", fill="both", expand=True, pady=self.px(6), padx=(0, self.px(8)))
        self.clear_button.bind("<Button-1>", lambda _e: self.clear())
        self.icon.bind("<Button-1>", self._magnifier)
        self.entry.bind("<Down>", lambda _e: self._move_recent(1))
        self.entry.bind("<Up>", lambda _e: self._move_recent(-1))
        self.entry.bind("<Return>", self._enter)
        self.entry.bind("<KP_Enter>", self._enter)
        self.entry.bind("<Escape>", self._escape)
        self.entry.bind("<FocusIn>", lambda _e: self._set_entry_focus(True), add="+")
        self.entry.bind("<FocusOut>", self._focus_out, add="+")
        look.trace(self, self.variable, self._typed)
        self.bind("<Destroy>", self._forget, add="+")
        self.restyle()

    def focus_set(self) -> None:  # type: ignore[override]
        self.entry.focus_set()

    def _apply_enabled(self) -> None:
        if not self.enabled:
            self._cancel()
            self._close_recent()
        self.restyle()

    @property
    def value(self) -> str:
        return self.variable.get()

    @value.setter
    def value(self, text: str) -> None:
        self.variable.set(str(text))

    def clear(self) -> None:
        """Empty the box and search for nothing at once."""
        if not self.enabled or not self.value:
            return
        self._cancel()
        self.variable.set("")
        if not look.alive(self):  # on_change destroyed the box
            return
        self._cancel()  # emptying the text scheduled a search of its own in change mode
        self._fire("")
        if look.alive(self):
            self.entry.focus_set()

    def search(self) -> None:
        """Search for the text now, and remember it when ``max_recent`` is set."""
        self._cancel()
        if self.enabled:
            self._remember(self.value)
            self._fire(self.value)

    # -- recent searches -----------------------------------------------------------------------------

    @property
    def is_open(self) -> bool:
        """Whether the list of recent searches shows."""
        return self._popup is not None and self._popup.is_open

    @property
    def recent(self) -> list[str]:
        """The recent searches, the newest first."""
        return list(self._recent)

    @recent.setter
    def recent(self, searches: Iterable[str]) -> None:
        self._recent = self._checked_recent(searches)
        self._close_recent()
        self.restyle()

    def clear_recent(self) -> None:
        """Forget the recent searches."""
        self.recent = []

    def _checked_recent(self, searches: Iterable[str]) -> list[str]:
        items = list(searches) if isinstance(searches, Iterable) and not isinstance(searches, str) else None
        if items is None or not all(isinstance(item, str) for item in items):
            raise ValueError(f"recent must be a list of texts, not {searches!r}")
        if items and not self.max_recent:
            raise ValueError(f"recent needs max_recent above 0, not {self.max_recent}")
        found: dict[str, str] = {}
        for item in items:
            if text := item.strip():
                found.setdefault(text.casefold(), text)
        return list(found.values())[: self.max_recent]

    def _remember(self, text: str) -> None:
        text = text.strip()
        if text and self.max_recent:
            others = [item for item in self._recent if item.casefold() != text.casefold()]
            self._recent = [text, *others][: self.max_recent]
            self.restyle()

    def _magnifier(self, _event: tk.Event) -> None:
        if self.is_open:
            self._close_recent()
            return
        if self.enabled:
            self.entry.focus_set()
            self._open_recent()

    def _open_recent(self) -> None:
        if not self.enabled or not self._recent or self.is_open:
            return
        self._popup = fieldbox.Drop(self, self._recent_closed, palette=self._override)
        panel = fieldbox.ListPanel(self._popup.body, boxed=False, rows=[*self._recent, CLEAR_RECENT], focusable=False,
                                   width=self.px(120))
        panel.apply_palette(self._override)
        self._list = panel.rows
        self._list.configure(height=min(RECENT_ROWS, len(self._recent) + 1) * self._list.row_height)
        self._list.on_pick = self._pick_recent
        panel.pack(fill="both", expand=True)
        self._popup.show()

    def _move_recent(self, step: int) -> str | None:
        if not self.max_recent:
            return None
        if self.is_open and self._list is not None:
            self._list.step(step)
        elif step > 0:
            self._open_recent()
        return "break"

    def _pick_recent(self, row: int) -> None:
        searches = self.recent
        self._close_recent()
        if row >= len(searches):
            self.clear_recent()
        else:
            self.variable.set(searches[row])
            if not look.alive(self):  # on_change destroyed the box
                return
            self.search()  # which also drops the search that changing the text scheduled
        if not look.alive(self):  # and on_search may have
            return
        self.entry.focus_set()
        self.entry.icursor("end")

    def _close_recent(self) -> None:
        if self._popup is not None:
            self._popup.close()

    def _recent_closed(self) -> None:
        self._popup, self._list = None, None

    def _focus_out(self, _event: tk.Event) -> None:
        self._set_entry_focus(False)
        look.later(self, lambda: None if self._entry_focus else self._close_recent(), 120)

    def _fire(self, text: str) -> None:
        if self.on_search is not None:
            self.on_search(text)

    def _enter(self, _event: tk.Event) -> str:
        if self.is_open and self._list is not None and self._list.current >= 0:
            self._pick_recent(self._list.current)
        else:
            self._close_recent()
            self.search()
        return "break"

    def _escape(self, _event: tk.Event) -> str | None:
        if self.is_open:
            self._close_recent()
            return "break"
        if not self.value:
            return None  # nothing to clear: the key is for the window, such as a dialog that closes
        self.clear()
        return "break"

    def _typed(self) -> None:
        self._close_recent()
        self._show_clear()
        self._changed()
        if look.alive(self) and self.search_on == "change" and self.enabled:
            self._cancel()
            self._pending = self.after(self.delay, self._due)

    def _due(self) -> None:
        self._pending = None
        self._fire(self.value)

    def _cancel(self) -> None:
        if self._pending is not None:
            self.after_cancel(self._pending)
            self._pending = None

    def _forget(self, event: tk.Event) -> None:
        if event.widget is self and self._pending is not None:
            self.after_cancel(self._pending)
            self._pending = None

    def _show_clear(self) -> None:
        if self.value and self.enabled:
            self.clear_button.pack(side="right", padx=(0, self.px(10)), before=self.entry)
        else:
            self.clear_button.pack_forget()

    def restyle(self) -> None:
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        palette = self.palette()
        on = self.enabled
        field = palette["surface"] if on else palette["surface_alt"]
        text = palette["text"] if on else palette["text_disabled"]
        self.configure(background=field, highlightthickness=0)
        self.backing.paint(field, *look.field_edge(self, palette, self._entry_focus and on))
        size = max(12, round(self.px(16)))
        muted = palette["text_muted"] if on else palette["text_disabled"]
        self.icon.configure(background=field, image=icons.image(self, "search", size, muted),
                            cursor="hand2" if on and self._recent else "")
        self.clear_button.configure(background=field, image=icons.image(self, "close", size, muted))
        font = look.font(self, "TkDefaultFont")
        self.entry.configure(background=field, foreground=text, insertbackground=text, disabledbackground=field,
                             disabledforeground=text, font=font, state="normal" if on else "disabled",
                             selectbackground=palette["accent"], selectforeground=palette["accent_text"])
        self._hint.restyle(field, palette["text_disabled"] if on else palette["text_disabled"], font)
        self._show_clear()


class TagInput(_Boxed):
    """Chips and an entry. ``value`` is the list of tags. Enter or a comma adds the text as a tag, Backspace in
    an empty box or the cross on a chip removes one. ``on_change(tags)`` runs after every change."""

    def __init__(self, master: tk.Misc, tags: Iterable[str] = (), suggestions: Iterable[str] = (), allow_duplicates: bool = False,
                 max_tags: int = 0, placeholder: str = "Add a tag", state: str = "normal", **options: Any) -> None:
        self.allow_duplicates = bool(allow_duplicates)
        self.max_tags = ctl.whole(max_tags, "max_tags", 0, 1000)
        self.suggestions = ctl.text_list(list(suggestions), "suggestions")
        options.setdefault("width", look.px(master, 260))
        options.setdefault("height", look.px(master, 36))
        super().__init__(master, borderwidth=0, takefocus=0, **options)
        self._setup_box(state)
        self._tags: list[str] = []
        self._chips: list[tk.Frame] = []
        self._popup: look.Popup | None = None
        self._listbox: tk.Listbox | None = None
        self._layout_job: str | None = None
        self.variable = tk.StringVar(self)
        self.entry = tk.Entry(self, textvariable=self.variable, relief="flat", borderwidth=0, highlightthickness=0)
        self._hint = look.Hint(self.entry, self.variable, placeholder)
        for tag in ctl.text_list(list(tags), "tags"):
            self._check_new(tag, self._tags)
            self._tags.append(tag)
        self.entry.bind("<Return>", self._enter)
        self.entry.bind("<KP_Enter>", self._enter)
        self.entry.bind("<BackSpace>", self._backspace)
        self.entry.bind("<Down>", lambda _e: self._move_suggestion(1))
        self.entry.bind("<Up>", lambda _e: self._move_suggestion(-1))
        self.entry.bind("<Escape>", self._escape)
        self.entry.bind("<FocusIn>", lambda _e: self._set_entry_focus(True), add="+")
        self.entry.bind("<FocusOut>", self._focus_out, add="+")
        self.bind("<Button-1>", lambda _e: self.entry.focus_set() if self.enabled else None)
        self.bind("<Configure>", lambda _e: self._schedule_layout(), add="+")
        self.bind("<Destroy>", self._forget, add="+")
        look.trace(self, self.variable, self._typed)
        self._rebuild()

    def focus_set(self) -> None:  # type: ignore[override]
        self.entry.focus_set()

    def _apply_enabled(self) -> None:
        self._rebuild()

    @property
    def value(self) -> list[str]:
        return list(self._tags)

    @value.setter
    def value(self, tags: Iterable[str]) -> None:
        fresh: list[str] = []
        for tag in ctl.text_list(list(tags), "tags"):
            self._check_new(tag, fresh)
            fresh.append(tag)
        if fresh != self._tags:
            self._tags = fresh
            self._rebuild()
            self._changed()

    def _check_new(self, tag: str, among: list[str]) -> None:
        if len(tag) > MAX_TAG:
            raise ValueError(f"a tag is at most {MAX_TAG} characters")
        if "," in tag:
            raise ValueError(f"a tag cannot contain a comma: {tag!r}")
        if not self.allow_duplicates and tag.lower() in {item.lower() for item in among}:
            raise ValueError(f"the tag {tag!r} is already there")
        if self.max_tags and len(among) >= self.max_tags:
            raise ValueError(f"at most {self.max_tags} tags")

    def add(self, text: str) -> bool:
        """Add ``text`` as a tag. False (and nothing changes) when it is empty, a duplicate, too long or one too many."""
        tag = str(text).strip()
        if not tag or not self.enabled or "," in tag:
            return False
        try:
            self._check_new(tag, self._tags)
        except ValueError:
            return False
        self._tags.append(tag)
        self._rebuild()
        self._changed()
        return True

    def remove(self, tag: str) -> bool:
        if not self.enabled or tag not in self._tags:
            return False
        self._tags.remove(tag)
        self._rebuild()
        self._changed()
        return True

    # -- typing --------------------------------------------------------------------------------------

    def _typed(self) -> None:
        text = self.variable.get()
        if "," in text:
            *done, rest = text.split(",")
            for part in done:
                self.add(part)
            text = rest.lstrip()
            self.variable.set(text)  # Tcl does not run this trace again for a write made inside it
        self._suggest(text)

    def _enter(self, _event: tk.Event) -> str:
        if self._listbox is not None and self._listbox.curselection():
            self._pick(self._listbox.get(self._listbox.curselection()[0]))
        elif self.add(self.variable.get()):
            self.variable.set("")
        return "break"

    def _backspace(self, _event: tk.Event) -> str | None:
        if not self.variable.get() and self._tags and self.enabled:
            self.remove(self._tags[-1])
            return "break"
        return None

    def _escape(self, _event: tk.Event) -> str | None:
        if self._popup is not None and self._popup.is_open:
            self._close_popup()
        elif self.variable.get():
            self.variable.set("")
        else:
            return None
        return "break"

    def _focus_out(self, _event: tk.Event) -> None:
        self._set_entry_focus(False)
        look.later(self, self._close_popup, 120)

    # -- suggestions ---------------------------------------------------------------------------------

    def _matches(self, text: str) -> list[str]:
        word = text.strip().lower()
        taken = set() if self.allow_duplicates else {item.lower() for item in self._tags}
        return [item for item in self.suggestions if word and word in item.lower() and item.lower() not in taken][:8]

    def _suggest(self, text: str) -> None:
        found = self._matches(text) if self.enabled else []
        if not found:
            self._close_popup()
            return
        if self._popup is None or not self._popup.is_open:
            self._popup = look.Popup(self.entry, on_close=self._popup_closed)
            palette = self.palette()
            self._listbox = tk.Listbox(
                self._popup, height=len(found), exportselection=False, activestyle="none", borderwidth=1, relief="solid",
                highlightthickness=0, background=palette["surface"], foreground=palette["text"],
                selectbackground=palette["accent"], selectforeground=palette["accent_text"], font=look.font(self, "TkDefaultFont"),
            )
            self._listbox.pack(fill="both", expand=True)
            self._listbox.bind("<ButtonRelease-1>", lambda _e: self._pick_clicked())
            self._popup.show(width=self.winfo_width())
        assert self._listbox is not None
        self._listbox.delete(0, "end")
        for item in found:
            self._listbox.insert("end", item)
        self._listbox.configure(height=len(found))

    def _move_suggestion(self, step: int) -> str | None:
        box = self._listbox
        if box is None or self._popup is None or not self._popup.is_open or not box.size():
            return None
        current = box.curselection()
        index = (current[0] + step) if current else (0 if step > 0 else box.size() - 1)
        index = max(0, min(box.size() - 1, index))
        box.selection_clear(0, "end")
        box.selection_set(index)
        box.see(index)
        return "break"

    def _pick_clicked(self) -> None:
        if self._listbox is not None and self._listbox.curselection():
            self._pick(self._listbox.get(self._listbox.curselection()[0]))

    def _pick(self, item: str) -> None:
        self._close_popup()
        if self.add(item):
            self.variable.set("")
        self.entry.focus_set()

    def _close_popup(self) -> None:
        popup, self._popup, self._listbox = self._popup, None, None
        if popup is not None and popup.is_open:
            popup.close()

    def _popup_closed(self) -> None:
        self._popup, self._listbox = None, None

    # -- chips and layout ----------------------------------------------------------------------------

    def _rebuild(self) -> None:
        for chip in self._chips:
            chip.destroy()
        self._chips = []
        palette = self.palette()
        on = self.enabled
        font = look.font(self, "TkDefaultFont", 0.95)
        for tag in self._tags:
            chip = tk.Frame(self, background=chip_colours(self, palette, on)[0])
            back = _Chip(chip, radius=6)
            label = tk.Label(chip, text=tag, font=font, borderwidth=0, padx=0, pady=0)
            label.pack(side="left", padx=(self.px(8), self.px(4) if on else self.px(8)), pady=self.px(2))
            if on:
                cross = tk.Label(chip, text="\u00d7", font=font, borderwidth=0, cursor="hand2", padx=0, pady=0)
                cross.pack(side="left", padx=(0, self.px(7)), pady=self.px(2))
                cross.bind("<Button-1>", lambda _e, t=tag: self.remove(t))
                cross.bind("<Enter>", lambda _e, c=cross: c.configure(foreground=self.palette()["danger"]))
                cross.bind("<Leave>", lambda _e, c=cross: c.configure(foreground=chip_colours(self, self.palette(), True)[1]))
            chip.backing = back  # type: ignore[attr-defined]
            self._chips.append(chip)
        self.restyle()
        self._schedule_layout()

    def restyle(self) -> None:
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        palette = self.palette()
        on = self.enabled
        field = palette["surface"] if on else palette["surface_alt"]
        font = look.font(self, "TkDefaultFont")
        super().configure(background=field, highlightthickness=0)
        self.backing.paint(field, *look.field_edge(self, palette, self._entry_focus and on))
        text = palette["text"] if on else palette["text_disabled"]
        self.entry.configure(background=field, foreground=text, insertbackground=text, disabledbackground=field, disabledforeground=text,
                             font=font, state="normal" if on else "disabled", selectbackground=palette["accent"],
                             selectforeground=palette["accent_text"])
        self._hint.restyle(field, palette["text_disabled"], font)
        for chip in self._chips:
            fill, ink = chip_colours(self, palette, on)
            chip.configure(background=fill)
            chip.backing.paint(fill, "" if on else palette["border"])  # type: ignore[attr-defined]
            for part in chip.winfo_children():
                if isinstance(part, tk.Label):
                    part.configure(background=fill, foreground=ink)

    def _schedule_layout(self) -> None:
        if self._layout_job is None:
            self._layout_job = look.later(self, self._layout)

    def _layout(self) -> None:
        self._layout_job = None
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        ring, gap = self.px(2), self.px(5)
        width = max(self.winfo_width() if self.winfo_width() > 4 else int(self.cget("width")), 40) - 2 * ring
        height = (self.winfo_height() if self.winfo_height() > 4 else int(self.cget("height"))) - 2 * ring
        row_h = self.entry.winfo_reqheight() + self.px(4)
        spots: list[tuple[tk.Misc, int, int, int]] = []
        x = y = gap
        for chip in self._chips:
            chip.update_idletasks()
            w = chip.winfo_reqwidth()
            if x + w > width - gap and x > gap:
                x, y = gap, y + row_h + gap
            spots.append((chip, x, y, w))
            x += w + gap
        entry_w = max(self.px(70), width - x - gap)
        if x + entry_w > width and x > gap:
            x, y = gap, y + row_h + gap
            entry_w = max(self.px(70), width - 2 * gap)
        spots.append((self.entry, x, y, entry_w))
        if y == gap:
            shift = (height - row_h) // 2 - gap  # one row sits in the middle and never covers the border
        else:
            shift = min(0, height - (y + row_h + gap))  # the row being typed in stays in view
        for part, left, top, wide in spots:
            part.place(x=left, y=top + shift, width=wide, height=row_h)

    def _forget(self, event: tk.Event) -> None:
        if event.widget is self:
            self._close_popup()


class Breadcrumb(ctl.Control):
    """A path drawn as links. ``on_select(index, path)`` runs when a segment is chosen (``path`` is the path up to
    and including it); the control does not change its own path. Left and Right move between segments, Enter or
    Space chooses. Segments that do not fit fold into a "..." menu."""

    default_size = (300, 28)
    FOLDED = -1
    on_select: Callable[[int, list[str]], Any] | None = None

    def __init__(self, master: tk.Misc, path: Iterable[str] = ("Home", "Projects", "TKraft"), separator: str = "\u203a",
                 state: str = "normal", **options: Any) -> None:
        self._path = ctl.text_list(list(path), "path")
        self.separator = str(separator) or "/"
        self._boxes: list[tuple[float, float, int]] = []
        self._hover: int | None = None
        self._cursor = max(0, len(self._path) - 1)
        self.menu: tk.Menu | None = None
        super().__init__(master, state=state, **options)
        self.listen("<Motion>", self._motion)
        self.listen("<Leave>", lambda _e: self._set_hover(None))
        self.listen("<ButtonRelease-1>", self._click)
        self.listen("<Left>", lambda _e: self._move(-1) or "break")
        self.listen("<Right>", lambda _e: self._move(1) or "break")
        for key in ("<Return>", "<KP_Enter>", "<space>"):
            self.listen(key, self._key)

    @property
    def path(self) -> list[str]:
        return list(self._path)

    @path.setter
    def path(self, path: Iterable[str]) -> None:
        self._path = ctl.text_list(list(path), "path")
        self._cursor = max(0, len(self._path) - 1)
        self.invalidate()

    value = path  # type: ignore[assignment]

    def select(self, index: int) -> None:
        """Choose segment ``index`` (what clicking it does)."""
        if not self.enabled or not 0 <= index < len(self._path):
            return
        self._cursor = index
        self.invalidate()
        if self.on_select is not None:
            self.on_select(index, self._path[: index + 1])

    def _hit(self, x: float) -> int | None:
        for left, right, index in self._boxes:
            if left <= x <= right:
                return index
        return None

    def _motion(self, event: tk.Event) -> None:
        self._set_hover(self._hit(event.x) if self.enabled else None)

    def _set_hover(self, index: int | None) -> None:
        if index != self._hover:
            self._hover = index
            self.configure(cursor="hand2" if index is not None else "")
            self.invalidate()

    def _click(self, event: tk.Event) -> None:
        if not self.enabled or not 0 <= event.y < self.winfo_height():
            return
        index = self._hit(event.x)
        if index is not None:
            self._activate(index)

    def _activate(self, index: int) -> None:
        if index == self.FOLDED:
            self._fold_menu()
        else:
            self.select(index)

    def _fold_menu(self) -> None:
        hidden = [i for i in range(len(self._path)) if i < self._first_shown]
        if not hidden:
            return
        if self.menu is not None:
            self.menu.destroy()
        self.menu = tk.Menu(self, tearoff=0)
        for i in hidden:
            self.menu.add_command(label=self._path[i], command=lambda n=i: self.select(n))
        try:
            self.menu.tk_popup(self.winfo_rootx(), self.winfo_rooty() + self.winfo_height())
        finally:
            self.menu.grab_release()

    def _order(self) -> list[int]:
        """The segments in the order the keys visit them (the fold first when there is one)."""
        shown = list(range(self._first_shown, len(self._path)))
        return ([self.FOLDED] if self._first_shown else []) + shown

    def _move(self, step: int) -> None:
        order = self._order()
        if self.enabled and order:
            at = order.index(self._cursor) if self._cursor in order else len(order) - 1
            self._cursor = order[max(0, min(len(order) - 1, at + step))]
            self.invalidate()

    def _key(self, _event: tk.Event) -> str:
        if self._cursor in self._order():
            self._activate(self._cursor)
        return "break"

    _first_shown = 0

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self._boxes = []
        if not self._path:
            return
        font = self.font()
        pad, gap = self.px(4), self.px(6)
        sep_w = font.measure(self.separator)
        fold_w = font.measure("\u2026")
        widths = [font.measure(item) for item in self._path]
        room = width - 2 * pad
        first = 0
        while first < len(self._path) - 1:
            used = sum(widths[first:]) + sep_w * (len(self._path) - first - 1) + 2 * gap * (len(self._path) - first - 1)
            if first:
                used += fold_w + sep_w + 2 * gap
            if used <= room:
                break
            first += 1
        self._first_shown = first
        if self._cursor not in self._order():
            self._cursor = len(self._path) - 1
        x = float(pad)
        ink = self.ink(palette, "text_muted")
        accent = palette["accent"] if self.enabled else palette["text_disabled"]
        y = height / 2

        def segment(index: int, text: str, last: bool) -> None:
            nonlocal x
            shown = ctl.fit_text(font, text, max(0, int(width - pad - x))) if last else text
            w = font.measure(shown)
            colour = self.ink(palette) if last else accent
            self.create_text(x, y, text=shown, anchor="w", font=self.font(1.0, "bold") if last and self.enabled else font, fill=colour)
            if self.enabled and self._hover == index:
                base = y + font.metrics("ascent") / 2 + self.px(1)
                self.create_line(x, base, x + w, base, fill=colour, width=self.px(1))
            if self._focused and self.enabled and self._cursor == index:
                self.ring(x - self.px(3), y - font.metrics("linespace") / 2 - self.px(1), x + w + self.px(3), y + font.metrics("linespace") / 2 + self.px(1), palette, 3)
            self._boxes.append((x - self.px(3), x + w + self.px(3), index))
            x += w

        def divider() -> None:
            nonlocal x
            x += gap
            self.create_text(x, y, text=self.separator, anchor="w", font=font, fill=ink)
            x += sep_w + gap

        if first:
            segment(self.FOLDED, "\u2026", False)
            divider()
        for index in range(first, len(self._path)):
            segment(index, self._path[index], index == len(self._path) - 1)
            if index < len(self._path) - 1:
                divider()
