"""Form field widgets that carry a typed value. Standard library only.

``RadioGroup``     one choice from a list of items; ``value`` is the selected item.
``CheckGroup``     any number of items; ``value`` is the list of selected items, in item order.
``PickerField``    an entry plus a button that opens the standard dialog for a file, a folder, a colour
                   or a font; ``value`` is the path, the ``#rrggbb`` colour or the font description.
``LabeledEntry``   an entry with text before it, text after it and a clear button.
``NumberEntry``    a number field: ``value`` is an int or a Decimal, or None when the field is empty.
``ShortcutEntry``  records the keys pressed: ``value`` is ``Ctrl+Shift+S`` and ``sequence`` is the Tk
                   sequence ``<Control-Shift-S>`` that a key binding takes.

Every widget has ``value``, ``watch(callback)``, ``unwatch(callback)``, ``set_enabled(flag)`` and an
``on_change`` attribute that is called with the new value. The ``value``, ``validate`` and
``bind`` modules work with them like with any other control.
"""

from __future__ import annotations

import math
import re
import tkinter as tk
from collections.abc import Callable
from decimal import Decimal
from tkinter import colorchooser, filedialog
from tkinter import font as tkfont
from typing import Any

from . import input
from . import theme as theme_api

ORIENTATIONS = ("vertical", "horizontal")
PICKER_MODES = ("file", "save", "folder", "color", "font")
Callback = Callable[[], None]


def _theme(widget: tk.Misc) -> Any:
    return theme_api.get(widget) if theme_api is not None else None


def _px(widget: tk.Misc, value: int) -> int:
    theme = _theme(widget)
    return theme.px(value) if theme is not None else value


def _keep_options(options: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in options.items() if value not in ("", None)}


class _Watchable:
    """The shared part: watchers, the ``on_change`` callback and enabled state."""

    on_change: Callable[[Any], Any] | None = None

    def _init_watch(self) -> None:
        self._watchers: list[Callback] = []
        self.on_change = None
        self._silent = 0

    def watch(self, callback: Callback) -> None:
        if callback not in self._watchers:
            self._watchers.append(callback)

    def unwatch(self, callback: Callback) -> None:
        if callback in self._watchers:
            self._watchers.remove(callback)

    def _changed(self) -> None:
        if self._silent:
            return
        for callback in list(self._watchers):
            callback()
        if self.on_change is not None:
            self.on_change(self.value)  # type: ignore[attr-defined]


# -- groups of choices ---------------------------------------------------------------------------------


class _Group(_Watchable, tk.Frame):
    """A frame of Radiobuttons or Checkbuttons laid out in columns."""

    BUTTON = tk.Radiobutton

    def __init__(
        self,
        master: tk.Misc,
        items: list[str] | tuple[str, ...] = (),
        orientation: str = "vertical",
        columns: int = 1,
        state: str = "normal",
        **options: Any,
    ) -> None:
        if orientation not in ORIENTATIONS:
            raise ValueError(f"orientation must be one of {', '.join(ORIENTATIONS)}, not {orientation!r}")
        if not isinstance(columns, int) or isinstance(columns, bool) or not 1 <= columns <= 50:
            raise ValueError("columns must be a whole number from 1 to 50")
        self._button_options = _keep_options({key: options.pop(key, "") for key in ("foreground", "font")})
        frame_options = _keep_options({key: options.pop(key, "") for key in ("background", "relief")})
        super().__init__(master, borderwidth=options.pop("borderwidth", 0), **frame_options)
        if options:
            raise TypeError(f"{type(self).__name__} does not take {', '.join(sorted(options))}")
        self._init_watch()
        self.orientation = orientation
        self.columns = columns
        self._buttons: list[tk.Widget] = []
        self._items: list[str] = []
        self._built = False
        self._state = state if state in {"normal", "disabled"} else "normal"
        self.items = list(items)

    @property
    def items(self) -> list[str]:
        return list(self._items)

    @items.setter
    def items(self, items: list[str] | tuple[str, ...]) -> None:
        texts = [str(item) for item in items]
        if len(set(texts)) != len(texts):
            raise ValueError("The items of a group must all be different")
        before = self.value if self._built else None
        selected = self._selected_for(texts)
        for button in self._buttons:
            button.destroy()
        self._buttons = []
        self._items = texts
        self._build()
        self._silent += 1
        try:
            self._select(selected)
        finally:
            self._silent -= 1
        self._layout()
        if before is not None and self.value != before:
            self._changed()  # a choice whose item went away is cleared, and the form is told
        self._built = True

    def _selected_for(self, texts: list[str]) -> Any:
        raise NotImplementedError

    def _build(self) -> None:
        raise NotImplementedError

    def _select(self, selected: Any) -> None:
        raise NotImplementedError

    def _layout(self) -> None:
        count = len(self._buttons)
        if not count:
            return
        columns = min(self.columns, count)
        rows = math.ceil(count / columns)
        for button in self._buttons:
            button.grid_forget()
        for index, button in enumerate(self._buttons):
            if self.orientation == "vertical":  # fill each column from the top, then the next column
                row, column = index % rows, index // rows
            else:  # fill each row from the left, then the next row
                row, column = index // columns, index % columns
            button.grid(row=row, column=column, sticky="w", padx=(0, _px(self, 12)), pady=(0, _px(self, 2)))

    def _decorate(self, button: tk.Widget) -> None:
        theme = _theme(self)
        if theme is not None:
            theme.indicator(button)

    def set_enabled(self, enabled: bool) -> None:
        self._state = "normal" if enabled else "disabled"
        for button in self._buttons:
            button.configure(state=self._state)

    @property
    def enabled(self) -> bool:
        return self._state != "disabled"

    def focus_set(self) -> None:
        if self._buttons:
            self._buttons[0].focus_set()


class RadioGroup(_Group):
    """One choice out of a list of items."""

    def __init__(self, master: tk.Misc, value: str = "", **options: Any) -> None:
        self._initial = str(value)
        self._variable = tk.StringVar(master, value="")
        super().__init__(master, **options)
        self.value = self._initial
        self._variable.trace_add("write", lambda *_args: self._changed())

    def _selected_for(self, texts: list[str]) -> str:
        if not self._built:  # the first assignment, from the constructor
            return self._initial if self._initial in texts else ""
        current = self._variable.get()
        return current if current in texts else ""  # a choice that went away is not replaced

    def _build(self) -> None:
        for text in self._items:
            button = tk.Radiobutton(
                self, text=text, value=text, variable=self._variable, anchor="w", state=self._state,
                **self._button_options,
            )
            self._decorate(button)
            self._buttons.append(button)

    def _select(self, selected: str) -> None:
        self._variable.set(selected)

    @property
    def value(self) -> str:
        """The selected item, or an empty text when none is selected."""
        return self._variable.get()

    @value.setter
    def value(self, item: str | None) -> None:
        text = "" if item is None else str(item)
        if text and text not in self._items:
            raise ValueError(f"{text!r} is not one of the items: {', '.join(self._items)}")
        self._variable.set(text)


class CheckGroup(_Group):
    """Any number of items out of a list."""

    def __init__(self, master: tk.Misc, value: list[str] | tuple[str, ...] = (), **options: Any) -> None:
        self._initial = [str(item) for item in value]
        self._variables: dict[str, tk.BooleanVar] = {}
        self._master_for_vars = master
        super().__init__(master, **options)
        self.value = [item for item in self._initial if item in self._items]

    def _selected_for(self, texts: list[str]) -> list[str]:
        current = [item for item, variable in self._variables.items() if variable.get()] if self._built else self._initial
        return [item for item in texts if item in current]

    def _build(self) -> None:
        self._variables = {}
        for text in self._items:
            variable = tk.BooleanVar(self, value=False)
            variable.trace_add("write", lambda *_args: self._changed())
            self._variables[text] = variable
            button = tk.Checkbutton(
                self, text=text, variable=variable, anchor="w", state=self._state, **self._button_options
            )
            self._decorate(button)
            self._buttons.append(button)

    def _select(self, selected: list[str]) -> None:
        for item, variable in self._variables.items():
            variable.set(item in selected)

    @property
    def value(self) -> list[str]:
        """The selected items, in the order of the items."""
        return [item for item, variable in self._variables.items() if variable.get()]

    @value.setter
    def value(self, chosen: list[str] | tuple[str, ...] | None) -> None:
        wanted = [] if chosen is None else [str(item) for item in chosen]
        unknown = [item for item in wanted if item not in self._items]
        if unknown:
            raise ValueError(f"Not items of this group: {', '.join(map(repr, unknown))}")
        self._silent += 1
        try:
            for item, variable in self._variables.items():
                variable.set(item in wanted)
        finally:
            self._silent -= 1
        self._changed()


# -- entry based fields -----------------------------------------------------------------------------------


class _EntryField(_Watchable, tk.Frame):
    """A frame that looks like one box: optional pieces around a flat Entry."""

    def _style_box(self) -> None:
        """One border around the whole field that follows the entry's colours and the focus."""
        theme = _theme(self)
        entry = self.entry
        background = str(entry.cget("background"))
        self.configure(background=background, highlightthickness=1, borderwidth=0)
        if theme is not None:
            ring = theme.colour("accent") if self._focused else theme.colour("border")
        else:
            ring = "#3b82f6" if self._focused else "#a0a0a0"
        self.configure(highlightbackground=ring, highlightcolor=ring)
        for piece in self._pieces:
            piece.configure(background=background)
        muted = theme.colour("text_muted") if theme is not None else "#6b7280"
        for piece in self._muted:
            piece.configure(foreground=muted)

    def _on_focus(self, focused: bool) -> None:
        self._focused = focused
        self._style_box()


class LabeledEntry(_EntryField):
    """An entry with text before and after it, and a button that clears it."""

    def __init__(
        self,
        master: tk.Misc,
        text: str = "",
        prefix: str = "",
        suffix: str = "",
        placeholder: str = "",
        clear_button: bool = True,
        input_mask: str = "",
        show: str = "",
        justify: str = "left",
        state: str = "normal",
        **options: Any,
    ) -> None:
        entry_options = _keep_options({key: options.pop(key, "") for key in ("foreground", "font")})
        options.pop("relief", None)  # the box draws its own border
        super().__init__(master, **_keep_options({"background": options.pop("background", "")}))
        if options:
            raise TypeError(f"LabeledEntry does not take {', '.join(sorted(options))}")
        self._init_watch()
        self._focused = False
        self.variable = tk.StringVar(self, value=text)
        self.entry = tk.Entry(
            self, textvariable=self.variable, borderwidth=0, highlightthickness=0, relief="flat",
            justify=justify, show=show, state=state, **entry_options,
        )
        self.prefix_label = tk.Label(self, text=prefix, borderwidth=0, padx=_px(self, 6), **self._label_font(entry_options))
        self.suffix_label = tk.Label(self, text=suffix, borderwidth=0, padx=_px(self, 6), **self._label_font(entry_options))
        self.clear_button = tk.Label(self, text="\u00d7", cursor="arrow", borderwidth=0, padx=_px(self, 6), **self._label_font(entry_options))
        self._pieces = [self.prefix_label, self.suffix_label, self.clear_button]
        self._muted = [self.prefix_label, self.suffix_label, self.clear_button]
        self._show_clear = bool(clear_button)
        self.clear_button.bind("<Button-1>", self._clear)
        self.entry.bind("<FocusIn>", lambda _e: self._on_focus(True), add="+")
        self.entry.bind("<FocusOut>", lambda _e: self._on_focus(False), add="+")
        self.variable.trace_add("write", lambda *_args: self._text_changed())
        self._arrange()
        if input_mask:
            input.attach_mask(self.entry, input_mask)
            self.tkrad_incomplete = self.entry.tkrad_incomplete  # the validator asks the field, the mask is on its entry
        if placeholder:
            input.attach_placeholder(self.entry, placeholder)
        self._style_box()
        theme = _theme(self)
        if theme is not None:
            theme.on_change(lambda _appearance: self._restyle())

    @staticmethod
    def _label_font(entry_options: dict[str, Any]) -> dict[str, Any]:
        return {"font": entry_options["font"]} if "font" in entry_options else {}

    def _restyle(self) -> None:
        if self.winfo_exists():
            self.after_idle(self._style_box)

    def _arrange(self) -> None:
        for piece in (self.prefix_label, self.entry, self.suffix_label, self.clear_button):
            piece.pack_forget()
        if self.prefix_label.cget("text"):
            self.prefix_label.pack(side="left", fill="y")
        if self._show_clear and self.variable.get() and str(self.entry.cget("state")) == "normal":
            self.clear_button.pack(side="right", fill="y")  # the right-hand pieces first, so a narrow field squeezes the entry
        if self.suffix_label.cget("text"):
            self.suffix_label.pack(side="right", fill="y")
        self.entry.pack(side="left", fill="both", expand=True, padx=_px(self, 4), pady=_px(self, 3))

    def _text_changed(self) -> None:
        self._arrange()
        self._changed()

    def _clear(self, _event: object = None) -> str:
        self.variable.set("")
        self.entry.focus_set()
        return "break"

    @property
    def value(self) -> str:
        return str(self.variable.get())

    @value.setter
    def value(self, text: Any) -> None:
        self.variable.set("" if text is None else str(text))

    def set_enabled(self, enabled: bool) -> None:
        self.entry.configure(state="normal" if enabled else "disabled")
        self._arrange()

    @property
    def enabled(self) -> bool:
        return str(self.entry.cget("state")) != "disabled"

    def focus_set(self) -> None:
        self.entry.focus_set()


class NumberEntry(_Watchable, tk.Entry):
    """An Entry that holds a number (see ``input.NumberBehaviour`` for how typing behaves)."""

    def __init__(
        self,
        master: tk.Misc,
        mode: str = "decimal",
        value: Any = "",
        minimum: Any = "",
        maximum: Any = "",
        decimals: int = 2,
        thousands: bool = False,
        symbol: str = "$",
        placeholder: str = "",
        justify: str = "right",
        state: str = "normal",
        **options: Any,
    ) -> None:
        self._variable = tk.StringVar(master)
        super().__init__(master, textvariable=self._variable, justify=justify, state=state, **_keep_options(options))
        self._init_watch()
        self._behaviour = input.attach_number(
            self, mode=mode, minimum=_decimal_or_none(minimum), maximum=_decimal_or_none(maximum),
            decimals=decimals, thousands=bool(thousands), symbol=symbol,
        )
        self._behaviour.set(value if value != "" else None)
        self._variable.trace_add("write", lambda *_args: self._changed())
        if placeholder:
            input.attach_placeholder(self, placeholder)

    @property
    def value(self) -> int | Decimal | None:
        """An int (whole-number field) or a Decimal; None for an empty field or text that is not a number."""
        return self._behaviour.value

    @value.setter
    def value(self, number: Any) -> None:
        self._behaviour.set(number)

    def set_enabled(self, enabled: bool) -> None:
        self.configure(state="normal" if enabled else "disabled")

    @property
    def enabled(self) -> bool:
        return str(self.cget("state")) != "disabled"


def _decimal_or_none(value: Any) -> Decimal | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, str):
        return input.values.parse_number(value)  # the same reading as the project check: "1,000" is 1000
    return Decimal(str(value))


# -- pickers -----------------------------------------------------------------------------------------------


def parse_filetypes(text: str) -> list[tuple[str, str]]:
    """``"Python|*.py;Text|*.txt *.md"`` becomes Tk filetypes; an empty text means every file."""
    found: list[tuple[str, str]] = []
    for part in (text or "").split(";"):
        if not part.strip():
            continue
        label, _, patterns = part.partition("|")
        if not patterns.strip():
            raise ValueError(f"file type {part!r} needs a name and patterns, such as 'Python|*.py'")
        found.append((label.strip(), patterns.strip()))
    return found or [("All files", "*.*")]


class PickerField(_EntryField):
    """An entry and a button that opens the standard dialog; ``value`` is what the dialog chose."""

    def __init__(
        self,
        master: tk.Misc,
        mode: str = "file",
        value: str = "",
        placeholder: str = "",
        title: str = "",
        file_types: str = "",
        button_text: str = "Browse...",
        state: str = "normal",
        **options: Any,
    ) -> None:
        if mode not in PICKER_MODES:
            raise ValueError(f"mode must be one of {', '.join(PICKER_MODES)}, not {mode!r}")
        parse_filetypes(file_types)
        entry_options = _keep_options({key: options.pop(key, "") for key in ("foreground", "font")})
        options.pop("relief", None)
        super().__init__(master, **_keep_options({"background": options.pop("background", "")}))
        if options:
            raise TypeError(f"PickerField does not take {', '.join(sorted(options))}")
        self._init_watch()
        self.mode, self.title, self.file_types = mode, title, file_types
        self._focused = False
        self.variable = tk.StringVar(self, value=value)
        self.swatch = tk.Label(self, width=2, borderwidth=1, relief="solid") if mode == "color" else None
        self.entry = tk.Entry(
            self, textvariable=self.variable, borderwidth=0, highlightthickness=0, relief="flat",
            state=state, **entry_options,
        )
        self.button = tk.Button(self, text=button_text or self._default_button(), command=self.choose, **self._button_font(entry_options))
        self._pieces = []  # the swatch keeps the colour it shows
        self._muted = []
        if self.swatch is not None:
            self.swatch.pack(side="left", padx=(_px(self, 4), 0), pady=_px(self, 4))
        self.button.pack(side="right", fill="y", padx=_px(self, 1), pady=_px(self, 1))  # first, so a narrow field squeezes the entry
        self.entry.pack(side="left", fill="both", expand=True, padx=_px(self, 4), pady=_px(self, 3))
        self.entry.bind("<FocusIn>", lambda _e: self._on_focus(True), add="+")
        self.entry.bind("<FocusOut>", lambda _e: self._on_focus(False), add="+")
        self.variable.trace_add("write", lambda *_args: self._text_changed())
        if placeholder:
            input.attach_placeholder(self.entry, placeholder)
        self._style_box()
        self._paint_swatch()
        theme = _theme(self)
        if theme is not None:
            theme.on_change(lambda _appearance: self._restyle())

    @staticmethod
    def _button_font(entry_options: dict[str, Any]) -> dict[str, Any]:
        return {"font": entry_options["font"]} if "font" in entry_options else {}

    def _default_button(self) -> str:
        return {"file": "Browse...", "save": "Browse...", "folder": "Browse...", "color": "Choose...", "font": "Choose..."}[self.mode]

    def _restyle(self) -> None:
        if self.winfo_exists():
            self.after_idle(self._after_theme)

    def _after_theme(self) -> None:
        self._style_box()
        self._paint_swatch()

    def _text_changed(self) -> None:
        self._paint_swatch()
        self._changed()

    def _paint_swatch(self) -> None:
        if self.swatch is None:
            return
        text = self.value
        try:
            self.winfo_rgb(text)
            shown = text
        except tk.TclError:
            shown = str(self.entry.cget("background"))
        self.swatch.configure(background=shown)

    def _style_box(self) -> None:
        super()._style_box()
        self.configure(background=str(self.entry.cget("background")))

    # -- the dialogs ---------------------------------------------------------------------------

    def choose(self) -> str | None:
        """Open the dialog; the answer becomes the value. Returns it, or None when cancelled."""
        answer = self.ask()
        if answer:
            self.variable.set(answer)
            return answer
        return None

    def ask(self) -> str:
        """Run the dialog and return its answer ("" when cancelled)."""
        current = self.value
        options: dict[str, Any] = {"parent": self.winfo_toplevel()}
        if self.title:
            options["title"] = self.title
        if self.mode in {"file", "save"}:
            options["filetypes"] = parse_filetypes(self.file_types)
            if current:
                import os

                options["initialdir"] = os.path.dirname(current) or None
                options["initialfile"] = os.path.basename(current)
            options = {key: value for key, value in options.items() if value}
            return str((filedialog.askopenfilename if self.mode == "file" else filedialog.asksaveasfilename)(**options) or "")
        if self.mode == "folder":
            if current:
                options["initialdir"] = current
            return str(filedialog.askdirectory(**options) or "")
        if self.mode == "color":
            try:
                self.winfo_rgb(current)
                options["color"] = current
            except tk.TclError:
                pass
            return str(colorchooser.askcolor(**options)[1] or "")
        return ask_font(self, current, self.title)

    @property
    def value(self) -> str:
        return str(self.variable.get())

    @value.setter
    def value(self, text: Any) -> None:
        self.variable.set("" if text is None else str(text))

    def set_enabled(self, enabled: bool) -> None:
        self.entry.configure(state="normal" if enabled else "disabled")
        self.button.configure(state="normal" if enabled else "disabled")

    @property
    def enabled(self) -> bool:
        return str(self.entry.cget("state")) != "disabled"

    def focus_set(self) -> None:
        self.entry.focus_set()


def font_description(family: str, size: int, *styles: str) -> str:
    """A font as one text a Tk widget accepts: ``Helvetica 12 bold``, with a family of several words in braces."""
    name = f"{{{family}}}" if " " in family else family
    return " ".join([name, str(size), *styles])


def ask_font(widget: tk.Misc, current: str = "", title: str = "") -> str:
    """Ask for a font with Tk's own chooser when it exists, else with a small list. "" when cancelled."""
    call = widget.tk.call
    try:
        call("tk", "fontchooser", "configure")
    except tk.TclError:
        return _font_list_dialog(widget, current, title)
    toplevel = widget.winfo_toplevel()
    chosen: list[str] = []
    finished = tk.BooleanVar(widget, value=False)

    def picked(description: str) -> None:
        parts = widget.tk.splitlist(description)
        if len(parts) >= 2:
            chosen.append(font_description(parts[0], int(float(parts[1])), *parts[2:]))

    def visibility(_event: object) -> None:
        if not int(call("tk", "fontchooser", "configure", "-visible")):
            finished.set(True)

    command = widget.register(picked)
    options = ["-parent", toplevel, "-command", command]
    if title:
        options += ["-title", title]
    if current:
        options += ["-font", current]
    call("tk", "fontchooser", "configure", *options)
    toplevel.bind("<<TkFontchooserVisibility>>", visibility, add="+")
    call("tk", "fontchooser", "show")
    widget.wait_variable(finished)
    toplevel.unbind("<<TkFontchooserVisibility>>")
    widget.deletecommand(command)
    return chosen[-1] if chosen else ""


def _font_list_dialog(widget: tk.Misc, current: str, title: str) -> str:
    window = tk.Toplevel(widget)
    window.title(title or "Choose font")
    window.transient(widget.winfo_toplevel())
    families = sorted(set(tkfont.families(widget)))
    box = tk.Listbox(window, exportselection=False, height=12)
    for family in families:
        box.insert("end", family)
    box.pack(fill="both", expand=True, padx=8, pady=8)
    size = tk.Spinbox(window, from_=6, to=72, width=5)
    size.delete(0, "end")
    size.insert(0, "12")
    size.pack(padx=8)
    answer: list[str] = []
    finished = tk.BooleanVar(window, value=False)

    def accept() -> None:
        if box.curselection():
            answer.append(font_description(families[box.curselection()[0]], int(size.get() or 12)))
        finished.set(True)

    tk.Button(window, text="OK", command=accept).pack(pady=8)
    window.protocol("WM_DELETE_WINDOW", lambda: finished.set(True))
    window.wait_variable(finished)
    window.destroy()
    return answer[0] if answer else ""


# -- shortcut recording ------------------------------------------------------------------------------------

MODIFIER_KEYS = frozenset({
    "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R", "Meta_L", "Meta_R", "Super_L", "Super_R",
    "Caps_Lock", "Num_Lock", "Scroll_Lock", "ISO_Level3_Shift", "Mode_switch",
})
KEY_NAMES = {
    "Return": "Enter", "KP_Enter": "Enter", "Escape": "Esc", "space": "Space", "Prior": "PageUp", "Next": "PageDown",
    "minus": "-", "plus": "+", "equal": "=", "comma": ",", "period": ".", "slash": "/", "backslash": "\\",
    "semicolon": ";", "apostrophe": "'", "bracketleft": "[", "bracketright": "]", "grave": "`",
}
NAME_KEYS = {name: key for key, name in KEY_NAMES.items() if key != "KP_Enter"}
MODIFIER_NAMES = (("Ctrl", "Control"), ("Alt", "Alt"), ("Shift", "Shift"))
SHORTCUT_PATTERN = re.compile(r"^(?:(?:Ctrl|Alt|Shift)\+)*[^\s+]+$|^(?:(?:Ctrl|Alt|Shift)\+)*\+$")
CLEARING_KEYS = frozenset({"BackSpace", "Delete"})
NEEDS_MODIFIER_UNLESS = frozenset({"Return", "KP_Enter", "Escape", "Tab", "Insert", "Home", "End", "Prior", "Next",
                                   "Up", "Down", "Left", "Right", "BackSpace", "Delete"}) | {f"F{n}" for n in range(1, 25)}


def shortcut_from_event(state: int, keysym: str, windowing: str = "x11") -> str | None:
    """The text for a key press (``Ctrl+Shift+S``), "" for a key that clears, None when it is not a shortcut.

    Modifier bits: Shift 0x1, Control 0x4, Alt 0x8 on X11 and macOS, 0x20000 on Windows. A letter or
    digit needs Ctrl or Alt: typing ``S`` alone is not a shortcut. The macOS and Windows bits come from
    the Tk documentation and were not run on those systems.
    """
    if keysym in MODIFIER_KEYS:
        return None
    alt = 0x20000 if windowing == "win32" else 0x8
    modifiers = [name for name, bit in (("Ctrl", 0x4), ("Alt", alt), ("Shift", 0x1)) if state & bit]
    if keysym in CLEARING_KEYS and not modifiers:
        return ""
    if keysym == "Tab" and not modifiers:
        return None  # Tab moves to the next control
    key = KEY_NAMES.get(keysym, keysym.upper() if len(keysym) == 1 else keysym)
    if keysym not in NEEDS_MODIFIER_UNLESS and not {"Ctrl", "Alt"} & set(modifiers):
        return None
    return "+".join([*modifiers, key])


def sequence_of(shortcut: str) -> str:
    """The Tk sequence of ``Ctrl+Shift+S``: ``<Control-Shift-S>``. Raises ValueError for text that is not a shortcut."""
    text = shortcut.strip()
    if not text:
        return ""
    if text == "+":
        modifiers, key = [], "+"
    elif text.endswith("++"):  # the plus key itself: Ctrl++
        modifiers, key = [item for item in text[:-2].split("+") if item], "+"
    else:
        *modifiers, key = text.split("+")
    names = {short: tk_name for short, tk_name in MODIFIER_NAMES}
    if not key or any(item not in names for item in modifiers) or len(set(modifiers)) != len(modifiers):
        raise ValueError(f"{shortcut!r} is not a shortcut such as Ctrl+Shift+S")
    keysym = NAME_KEYS.get(key, key)
    if len(keysym) == 1 and keysym.isalpha():
        keysym = keysym.upper() if "Shift" in modifiers else keysym.lower()
    sequence = "-".join([*(names[item] for item in modifiers), keysym])
    return f"<{sequence}>"


def shortcut_of(sequence: str) -> str:
    """The text of a Tk key sequence: ``<Control-Shift-S>`` becomes ``Ctrl+Shift+S``."""
    match = re.fullmatch(r"<((?:[A-Za-z0-9]+-)*)([A-Za-z0-9_]+)>", sequence.strip())
    if not match:
        raise ValueError(f"{sequence!r} is not a key sequence such as <Control-s>")
    reverse = {tk_name: short for short, tk_name in MODIFIER_NAMES}
    modifiers = [part for part in match.group(1).split("-") if part]
    if any(part not in reverse for part in modifiers):
        raise ValueError(f"{sequence!r} has a modifier a shortcut cannot hold")
    keysym = match.group(2)
    key = KEY_NAMES.get(keysym, keysym.upper() if len(keysym) == 1 else keysym)
    ordered = [short for short, tk_name in MODIFIER_NAMES if tk_name in modifiers or (short == "Shift" and keysym.isupper() and len(keysym) == 1)]
    return "+".join([*ordered, key])


class ShortcutEntry(_Watchable, tk.Entry):
    """Press the keys of a shortcut; the field shows them. Backspace or Delete alone clears it."""

    def __init__(self, master: tk.Misc, value: str = "", placeholder: str = "Press the keys", state: str = "normal", **options: Any) -> None:
        self._variable = tk.StringVar(master)
        super().__init__(master, textvariable=self._variable, state="normal", **_keep_options(options))
        self._init_watch()
        self._hint = placeholder
        self._enabled = state != "disabled"
        self.value = value
        self.bind("<KeyPress>", self._record)
        self.bind("<<Paste>>", lambda _e: "break")
        self.bind("<<Cut>>", lambda _e: "break")
        self.bind("<Button-3>", lambda _e: "break")
        if not self._enabled:
            self.configure(state="disabled")
        if placeholder:
            input.attach_placeholder(self, placeholder)
        self._variable.trace_add("write", lambda *_args: self._changed())

    def _record(self, event: tk.Event) -> str | None:
        if not self._enabled:
            return None
        found = shortcut_from_event(event.state, str(event.keysym), str(self.tk.call("tk", "windowingsystem")))
        if found is None:
            # Tab still moves to the next control; every other key that is no shortcut is swallowed, so nothing is typed.
            return None if str(event.keysym) in {"Tab", "ISO_Left_Tab"} else "break"
        self._variable.set(found)
        return "break"

    @property
    def value(self) -> str:
        """The shortcut as text, such as ``Ctrl+Shift+S``; empty when none is set."""
        return str(self._variable.get())

    @value.setter
    def value(self, shortcut: Any) -> None:
        text = "" if shortcut is None else str(shortcut).strip()
        if text.startswith("<"):
            text = shortcut_of(text)
        sequence_of(text)  # raises ValueError for text that is not a shortcut
        self._variable.set(text)

    @property
    def sequence(self) -> str:
        """The Tk key sequence for ``bind`` and for key binding properties, such as ``<Control-Shift-S>``."""
        return sequence_of(self.value)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self.configure(state="normal" if enabled else "disabled")

    @property
    def enabled(self) -> bool:
        return self._enabled
