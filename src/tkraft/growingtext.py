"""A text field of several lines that grows with its text. Standard library only.

    message = GrowingText(parent, placeholder="Write a message", max_lines=8, submit_on_enter=True)
    message.pack(fill="x")
    message.on_submit = send               # Enter sends, Shift+Enter makes a new line
    message.on_change = lambda text: print(len(text))

The field is ``min_lines`` high when it is empty, grows as lines are added or wrap, and stops at ``max_lines``, after
which it scrolls. ``value`` is the text. ``text`` is the ``tk.Text`` inside, for everything that has no method here.
It has the outline, focus, ``state``, ``invalid`` and record binding of the other fields.
"""

from __future__ import annotations

import contextlib
import tkinter as tk
from collections.abc import Callable
from tkinter import ttk
from typing import Any

from . import ctl as ctl
from . import fieldbox as fieldbox
from . import look as look

# The command of the Text goes through this, so that every change is heard at once, whether it came from the keyboard,
# from the program or from an undo, and so that what is typed beyond the maximum length is cut before it is inserted.
# It is Tcl so that an error of the Text command (Tk's own bindings catch some) stays an ordinary Tcl error.
_COMMAND = """
proc %(name)s {args} {
    set what [lindex $args 0]
    if {$what eq "insert" || $what eq "replace"} {
        set args [%(clip)s {*}$args]
        if {![llength $args]} return
    }
    set result [%(inner)s {*}$args]
    if {$what in {insert delete replace} || ($what eq "edit" && [lindex $args 1] in {undo redo})} {
        %(told)s
    }
    return $result
}
"""


class GrowingText(look.StateOption, look.Watchable, tk.Frame):
    """A multi-line text field that grows from ``min_lines`` to ``max_lines``. See the module text."""

    STATES = ("normal", "readonly", "disabled")
    OWN = ("min_lines", "max_lines", "placeholder", "max_length", "submit_on_enter")
    posts_on_exit = True  # bound to a record, what is typed is stored when the field is left, not on every key
    on_submit: Callable[[str], Any] | None = None

    def __init__(self, master: tk.Misc, value: str = "", min_lines: int = 1, max_lines: int = 6, placeholder: str = "",
                 max_length: int = 0, submit_on_enter: bool = False, state: str = "normal", width: int = 30, **options: Any) -> None:
        self._check_state(state)
        self._min, self._max = self._check_lines(min_lines, max_lines)
        self._limit = ctl.whole(max_length, "max_length", 0)
        width = ctl.whole(width, "width", 1)
        super().__init__(master, borderwidth=0, highlightthickness=0, takefocus=0, **options)
        self._init_watch()
        self._init_state(state)
        self.submit_on_enter = bool(submit_on_enter)
        self._placeholder = "" if placeholder is None else str(placeholder)
        self._invalid = self._hovered = self._entry_focus = False
        self._unlimited = False  # the program is setting the value
        self._quiet = False
        self._shown = ""  # the text as last reported
        self._width = 0  # of the text when its lines were counted
        self._job: str | None = None
        self._follow = False  # the next count brings the cursor into view
        self.backing = fieldbox.Edge(self)
        self.text = tk.Text(self, width=width, height=self._min, wrap="word", undo=True, padx=0, pady=0, borderwidth=0,
                            highlightthickness=0, relief="flat", spacing1=0, spacing2=0, spacing3=0)
        self.bar = ttk.Scrollbar(self, orient="vertical", command=self.text.yview, takefocus=0)
        self.text.configure(yscrollcommand=self.bar.set)
        self.hint = tk.Label(self.text, borderwidth=0, padx=0, pady=0, anchor="w", cursor="xterm")
        self._hook()
        self._wire()
        self.value = value
        look.follow(self, self.restyle)
        self._apply_enabled()

    @staticmethod
    def _check_lines(min_lines: Any, max_lines: Any) -> tuple[int, int]:
        low = ctl.whole(min_lines, "min_lines", 1)
        high = ctl.whole(max_lines, "max_lines", 1)
        if high < low:
            raise ValueError(f"max_lines ({high}) must not be below min_lines ({low})")
        return low, high

    # -- the Text underneath ------------------------------------------------------------------------

    def _hook(self) -> None:
        name = str(self.text)
        self._inner = f"{name}_growing"
        self.text.tk.call("rename", name, self._inner)
        self.text.tk.eval(_COMMAND % {"name": name, "inner": self._inner,
                                      "clip": self.text.register(self._clip), "told": self.text.register(self._told)})

        def unhook(event: tk.Event) -> None:
            if event.widget is self.text:
                with contextlib.suppress(tk.TclError):  # Tk removes only the command it made itself
                    self.text.tk.call("rename", name, "")

        self.text.bind("<Destroy>", unhook, add="+")

    def _length(self, first: str = "1.0", last: str = "end-1c") -> int:
        return len(str(self.text.tk.call(self._inner, "get", first, last)))

    def _clip(self, what: str, *arguments: str) -> tuple[str, ...]:
        """The arguments of ``insert`` or ``replace`` with the new text cut to the room that is left; empty for none."""
        whole = (what, *arguments)
        if not self._limit or self._unlimited:
            return whole
        head = 1 if what == "insert" else 2
        room = self._limit - self._length()
        if what == "replace":
            room += self._length(arguments[0], arguments[1])
        kept = list(arguments[head:])
        offered = sum(len(chunk) for chunk in kept[::2])
        if offered <= max(0, room):
            return whole
        for place in range(0, len(kept), 2):  # chunks of text, each may be followed by its tags
            kept[place] = kept[place][:max(0, room)]
            room -= len(kept[place])
        if what == "insert" and not any(kept[::2]):
            return ()
        return (what, *arguments[:head], *kept)

    def _told(self) -> None:
        """The text may have changed."""
        if self._quiet:
            return
        now = self.get()
        if now == self._shown:
            return
        self._shown = now
        self._place_hint()
        self._follow = True
        self._schedule()
        self._changed()  # last: it may destroy the field

    def _wire(self) -> None:
        text = self.text
        tags = text.bindtags()
        text.bindtags((tags[0], str(self), *tags[1:]))  # a binding on the field hears the events of the text
        text.bind("<FocusIn>", lambda _event: self._focus_changed(True), add="+")
        text.bind("<FocusOut>", lambda _event: self._focus_changed(False), add="+")
        text.bind("<Configure>", self._resized, add="+")
        for sequence in ("<Return>", "<KP_Enter>"):
            text.bind(sequence, self._entered, add="+")
        text.bind("<Tab>", lambda _event: self._leave(1), add="+")
        for sequence in ("<Shift-Tab>", "<ISO_Left_Tab>"):
            with contextlib.suppress(tk.TclError):  # the second name exists on X11 only
                text.bind(sequence, lambda _event: self._leave(-1), add="+")
        text.bind("<Button-1>", lambda _event: text.focus_set() if self.enabled else None, add="+")
        self.hint.bind("<Button-1>", lambda _event: text.focus_set() if self.enabled else None)
        self.backing.bind("<Button-1>", lambda _event: text.focus_set() if self.enabled else None)
        self.bind("<Enter>", self._pointer, add="+")
        self.bind("<Leave>", self._pointer, add="+")

    def _leave(self, way: int) -> str:
        target = self.text.tk_focusNext() if way > 0 else self.text.tk_focusPrev()
        if target is not None:
            target.focus_set()
        return "break"

    def _entered(self, event: tk.Event) -> str | None:
        """Enter submits when asked to; with Shift it makes a line, as Enter does otherwise."""
        if not self.submit_on_enter or event.state & 0x1:  # type: ignore[operator]
            return None
        self.submit()
        return "break"

    def submit(self) -> None:
        """Hand the text to ``on_submit``, as Enter does with ``submit_on_enter``. Only a field in the normal state submits."""
        if self.state == "normal" and self.on_submit is not None:
            self.on_submit(self.get())

    # -- the text -------------------------------------------------------------------------------------

    def get(self, first: str = "1.0", last: str = "end-1c") -> str:
        return str(self.text.get(first, last))

    def insert(self, index: Any, text: str) -> None:
        """Insert as typing does: nothing happens in a field that is not ``normal``, and ``max_length`` holds."""
        self.text.insert(index, text)

    def delete(self, first: Any, last: Any = None) -> None:
        self.text.delete(first, last)

    @property
    def value(self) -> str:
        return self.get()

    @value.setter
    def value(self, value: Any) -> None:
        """Set the whole text, whatever the state or ``max_length``. It cannot be undone with Ctrl+Z."""
        new = "" if value is None else str(value)
        if new == self.get():
            return
        state = str(self.text.cget("state"))
        self._unlimited = self._quiet = True
        try:
            self.text.configure(state="normal")
            self.text.replace("1.0", "end-1c", new)
            self.text.edit_reset()
            self.text.mark_set("insert", "end-1c")
        finally:
            self.text.configure(state=state)
            self._unlimited = self._quiet = False
        self._told()

    def clear(self) -> None:
        """Empty the field."""
        self.value = ""

    def focus_set(self) -> None:
        self.text.focus_set()

    focus = focus_set  # type: ignore[assignment]

    def focus_force(self) -> None:
        self.text.focus_force()

    # -- the height -----------------------------------------------------------------------------------

    def _resized(self, event: tk.Event) -> None:
        if event.width != self._width:  # a new height alone changes no line, so this cannot run in a circle
            self._width = event.width
            self._schedule()

    def _schedule(self) -> None:
        if self._job is None:
            self._job = look.later(self, self._fit)

    def _count(self) -> int:
        """How many lines the text takes, wrapped lines included, counted no further than one past ``max_lines``.
        Before it is shown only the line breaks count.

        Counting every line of a long wrapped paragraph takes seconds, and more than ``max_lines`` changes nothing.
        """
        if self.text.winfo_width() <= 1:
            return self.get().count("\n") + 1
        far = self.text.index(f"1.0 +{self._max} display lines")
        if self.text.compare(far, ">", "end-1c"):  # past the last line it goes on to the end that Tk adds
            far = "end-1c"
        return int(self.tk.call(self._inner, "count", "-displaylines", "1.0", far) or 0) + 1

    def _fit(self) -> None:
        self._job = None
        lines = self._count()
        high = max(self._min, min(self._max, lines))
        if int(self.text.cget("height")) != high:
            self.text.configure(height=high)
        if lines > self._max:
            self.bar.place(relx=1, x=-look.Backing.INSET, y=look.Backing.INSET, relheight=1, height=-2 * look.Backing.INSET, anchor="ne")
            self.bar.lift()
            if self._follow:
                self.text.see("insert")
        else:
            self.bar.place_forget()
            self.text.yview_moveto(0)  # it scrolled while it was still too low
        self._follow = False

    # -- options ---------------------------------------------------------------------------------------

    def configure(self, cnf: Any = None, **options: Any) -> Any:
        """Frame options, ``state``, ``width`` (in characters) and the options of the constructor."""
        if isinstance(cnf, str):
            name = cnf.lstrip("-")
            if name in self.OWN:
                return (name, name, name.capitalize(), "", self.cget(name))
            return self.text.configure(name) if name == "width" else super().configure(name)
        options = {**(cnf or {}), **options}
        if not options:
            return {**super().configure(), **{name: self.configure(name) for name in self.OWN}}
        own = {name: options.pop(name) for name in self.OWN if name in options}
        low, high = self._check_lines(own.get("min_lines", self._min), own.get("max_lines", self._max))
        limit = ctl.whole(own.get("max_length", self._limit), "max_length", 0)
        if "width" in options:
            self.text.configure(width=ctl.whole(options.pop("width"), "width", 1))
        self._min, self._max = low, high
        if limit != self._limit:
            self._limit = limit
            self.text.edit_reset()  # an undo must not bring back what was longer than the new limit
        if "submit_on_enter" in own:
            self.submit_on_enter = bool(own["submit_on_enter"])
        if "placeholder" in own:
            self._placeholder = "" if own["placeholder"] is None else str(own["placeholder"])
            self.restyle()
        result = super().configure(**options) if options else None
        self._schedule()
        return result

    config = configure

    def cget(self, key: str) -> Any:
        name = key.lstrip("-")
        values = {"min_lines": self._min, "max_lines": self._max, "placeholder": self._placeholder, "max_length": self._limit,
                  "submit_on_enter": self.submit_on_enter}
        if name in values:
            return values[name]
        return self.text.cget(name) if name == "width" else super().cget(name)

    # -- state and look --------------------------------------------------------------------------------

    @property
    def invalid(self) -> bool:
        """Whether the field has the red outline."""
        return self._invalid

    @invalid.setter
    def invalid(self, wrong: bool) -> None:
        if bool(wrong) != self._invalid:
            self._invalid = bool(wrong)
            self.restyle()

    def _apply_enabled(self) -> None:
        state = self.state
        self.text.configure(state="normal" if state == "normal" else "disabled", takefocus=0 if state == "disabled" else 1)
        self.restyle()

    def _focus_changed(self, focused: bool) -> None:
        self._entry_focus = focused
        self.restyle()

    def _pointer(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        inside = event.type == tk.EventType.Enter or (0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height())
        if inside != self._hovered:
            self._hovered = inside
            self.restyle()

    def _place_hint(self) -> None:
        if self._placeholder and not self._shown:
            self.hint.place(x=look.px(self, 2), y=0, relwidth=1)  # the cursor stays visible before it
        else:
            self.hint.place_forget()

    def restyle(self) -> None:
        """Colour everything for the present state and theme, and measure the lines again."""
        if not look.alive(self):
            return
        palette, state = look.colours(self), self.state
        field = palette["surface"] if state == "normal" else palette["surface_alt"]
        ink = palette["text_disabled"] if state == "disabled" else palette["text"]
        lit = self._entry_focus and state != "disabled"
        edge = look.field_edge(self, palette, lit, self._invalid and state != "disabled")
        if self._hovered and state == "normal" and edge[0] == palette["border"]:
            edge = (fieldbox.hover_border(self, palette), edge[1])
        tk.Frame.configure(self, background=field)
        self.backing.paint(field, *edge)
        font = look.font(self)
        self.text.configure(background=field, foreground=ink, insertbackground=ink, font=font, highlightthickness=0, borderwidth=0,
                            selectbackground=palette["accent"], selectforeground=palette["accent_text"],
                            inactiveselectbackground=palette["accent"], cursor="xterm" if state != "disabled" else "arrow")
        muted = palette["text_disabled"] if state == "disabled" else palette["text_muted"]
        self.hint.configure(text=self._placeholder, background=field, foreground=muted, font=font)
        fieldbox.paint_bar(self.bar, field)
        line = font.metrics("linespace")
        spare = max(look.px(self, 8), look.px(self, fieldbox.HEIGHT) - line)  # one line is as high as the other fields
        edge_room = look.px(self, fieldbox.EDGE)
        # The room at the right is there whether or not the scroll bar shows, so showing it wraps nothing anew.
        right = max(edge_room, self.bar.winfo_reqwidth() + look.Backing.INSET)
        self.text.pack(fill="both", expand=True, padx=(edge_room, right), pady=(spare // 2, spare - spare // 2))
        self._place_hint()
        self._schedule()


__all__ = ["GrowingText"]
