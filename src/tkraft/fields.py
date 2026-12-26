"""Form field widgets that carry a typed value. Standard library only.

``RadioGroup``     one choice from a list of items; ``value`` is the selected item.
``CheckGroup``     any number of items; ``value`` is the list of selected items, in item order.
``PickerField``    an entry plus a button that opens the standard dialog for a file, a folder, a colour
                   or a font; ``value`` is the path, the ``#rrggbb`` colour or the font description.
``LabeledEntry``   an entry with an icon or text before it, text after it and a clear button.
``NumberEntry``    a number field: ``value`` is an int or a Decimal, or None when the field is empty.
``ShortcutEntry``  records the keys pressed: ``value`` is ``Ctrl+Shift+S`` and ``sequence`` is the Tk
                   sequence ``<Control-Shift-S>`` that a key binding takes.

Every widget has ``value``, ``watch(callback)``, ``unwatch(callback)``, a ``state`` option, ``set_enabled(flag)`` and
an ``on_change`` attribute that is called with the new value. The entry fields also have ``entry`` (the Tk
entry inside the rounded box), its ``get``, ``insert`` and ``delete``, and ``invalid`` for a red outline. The ``value``, ``validate`` and
``bind`` modules work with them like with any other control.
"""

from __future__ import annotations

import math
import re
import tkinter as tk
from collections.abc import Mapping
from decimal import Decimal
from tkinter import colorchooser, filedialog, ttk
from tkinter import font as tkfont
from typing import Any

from . import fieldbox as fieldbox
from . import input
from . import look as look
from . import paint as paint
from . import press as press

ORIENTATIONS = ("vertical", "horizontal")
PICKER_MODES = ("file", "save", "folder", "color", "font")


def _keep_options(options: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in options.items() if value not in ("", None)}


# -- groups of choices ---------------------------------------------------------------------------------


class _Group(look.StateOption, look.Watchable, tk.Frame):
    """A frame of radio buttons or check boxes laid out in columns. Tab stops once in it, at the chosen or the last
    used one; the arrow keys go from there."""

    STYLE = "TRadiobutton"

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
            raise ValueError(f"columns must be a whole number from 1 to 50, not {columns!r}")
        self._check_state(state)
        self._button_options = _keep_options({key: options.pop(key, "") for key in ("foreground", "font")})
        self._back = options.pop("background", "")
        frame_options = _keep_options({"relief": options.pop("relief", "")})
        super().__init__(master, borderwidth=options.pop("borderwidth", 0), **frame_options)
        if options:
            raise TypeError(f"{type(self).__name__} does not take {', '.join(sorted(options))}")
        self._init_watch()
        self._init_state(state)
        self.orientation = orientation
        self.columns = columns
        self._buttons: list[Any] = []
        self._items: list[str] = []
        self._at = 0  # the button that Tab goes to
        self._built = False
        self.items = list(items)
        look.follow(self, self.restyle)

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
        self._at = 0
        self._build()
        self._silent += 1
        try:
            self._select(selected)
        finally:
            self._silent -= 1
        self._layout()
        self._apply_enabled()
        if before is not None and self.value != before:
            self._changed()  # a choice whose item went away is cleared, and the form is told
        self._built = True

    def _selected_for(self, texts: list[str]) -> Any:
        raise NotImplementedError

    def _build(self) -> None:
        raise NotImplementedError

    def _select(self, selected: Any) -> None:
        raise NotImplementedError

    def _add(self, button: Any) -> None:
        index = len(self._buttons)
        self._buttons.append(button)
        button.bind("<FocusIn>", lambda _event: self._stop_at(index))
        for key, step in (("<Up>", -1), ("<Left>", -1), ("<Down>", 1), ("<Right>", 1)):
            button.bind(key, lambda _event, step=step: self._step_from(index, step))

    def _stop_at(self, index: int) -> None:
        """Make one button the only one in the Tab order."""
        self._at = index
        for number, button in enumerate(self._buttons):
            button.configure(takefocus="ttk::takefocus" if number == index else 0)

    def _step_from(self, index: int, step: int) -> str:
        if self.enabled:
            target = (index + step) % len(self._buttons)
            self._buttons[target].focus_set()
            self._stepped_to(target)
        return "break"

    def _stepped_to(self, index: int) -> None:
        """The arrow keys went to a button."""

    def _layout(self) -> None:
        count = len(self._buttons)
        if not count:
            return
        columns = min(self.columns, count)
        rows = math.ceil(count / columns)
        for index, button in enumerate(self._buttons):
            if self.orientation == "vertical":  # fill each column from the top, then the next column
                row, column = index % rows, index // rows
            else:  # fill each row from the left, then the next row
                row, column = index // columns, index % columns
            last = column == (count - 1) // rows if self.orientation == "vertical" else column == columns - 1
            button.grid(row=row, column=column, sticky="w", padx=(0, 0 if last else look.px(self, 20)), pady=look.px(self, 1))

    def restyle(self) -> None:
        if not fieldbox.alive(self):
            return
        back = str(self._back) or fieldbox.outside(self)
        tk.Frame.configure(self, background=back)
        style = fieldbox.style_on(self, self.STYLE, back, **self._button_options)
        for button in self._buttons:
            button.configure(style=style)

    def _apply_enabled(self) -> None:
        for button in self._buttons:
            button.configure(state="normal" if self.enabled else "disabled")
        if self._buttons:
            self._stop_at(self._at)
        self.restyle()

    def focus_set(self) -> None:
        if self._buttons:
            self._buttons[self._at].focus_set()

    focus = focus_set  # type: ignore[assignment]


class RadioGroup(_Group):
    """One choice out of a list of items. The arrow keys choose the next one."""

    def __init__(self, master: tk.Misc, value: str = "", **options: Any) -> None:
        self._initial = str(value)
        self._variable = tk.StringVar(master, value="")
        super().__init__(master, **options)
        self.value = self._initial
        look.trace(self, self._variable, self._chosen)

    def _selected_for(self, texts: list[str]) -> str:
        if not self._built:  # the first assignment, from the constructor
            return self._initial if self._initial in texts else ""
        current = self._variable.get()
        return current if current in texts else ""  # a choice that went away is not replaced

    def _build(self) -> None:
        for text in self._items:
            self._add(ttk.Radiobutton(self, text=text, value=text, variable=self._variable))

    def _select(self, selected: str) -> None:
        self._variable.set(selected)
        if selected:
            self._at = self._items.index(selected)

    def _stepped_to(self, index: int) -> None:
        self._variable.set(self._items[index])

    def _chosen(self) -> None:
        if self.value in self._items:
            self._stop_at(self._items.index(self.value))
        self._changed()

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
    """Any number of items out of a list. The arrow keys move, Space checks."""

    STYLE = "TCheckbutton"

    def __init__(self, master: tk.Misc, value: list[str] | tuple[str, ...] = (), **options: Any) -> None:
        self._initial = [str(item) for item in value]
        self._variables: dict[str, tk.BooleanVar] = {}
        super().__init__(master, **options)
        self.value = [item for item in self._initial if item in self._items]

    def _selected_for(self, texts: list[str]) -> list[str]:
        current = [item for item, variable in self._variables.items() if variable.get()] if self._built else self._initial
        return [item for item in texts if item in current]

    def _build(self) -> None:
        self._variables = {}
        for text in self._items:
            variable = self._variables[text] = tk.BooleanVar(self, value=False)
            button = ttk.Checkbutton(self, text=text, variable=variable)
            look.trace(button, variable, self._changed)  # new items replace the button and its variable
            self._add(button)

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
            self._select(wanted)
        finally:
            self._silent -= 1
        self._changed()


# -- entry based fields -----------------------------------------------------------------------------------


class LabeledEntry(fieldbox.FieldBox):
    """An entry with an icon and text before it, text after it, and a button that clears it."""

    posts_on_exit = True  # bound to a record, what is typed is stored when the field is left, not on every key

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
        icon: str = "",
        **options: Any,
    ) -> None:
        icon = press.icon_name(icon, "icon")
        super().__init__(master, state=state, **options)
        self.variable = tk.StringVar(self, value=text)
        self._make_entry(self.variable, justify=justify, show=show)
        self.icon_label = fieldbox.FieldIcon(self, icon) if icon else None
        self.prefix_label, self.suffix_label = (tk.Label(self, text=part, borderwidth=0, padx=0, pady=0) for part in (prefix, suffix))
        for label in (self.prefix_label, self.suffix_label):
            label.bind("<Button-1>", lambda _event: self.entry.focus_set())
        self.clear_button = fieldbox.FieldIcon(self, "close", self.clear)
        self._can_clear = bool(clear_button)
        look.trace(self, self.variable, self._text_changed)
        if input_mask:
            input.attach_mask(self.entry, input_mask)
            self.tkrad_incomplete = self.entry.tkrad_incomplete  # the validator asks the field, the mask is on its entry
        if placeholder:
            input.attach_placeholder(self.entry, placeholder)
        self._finish()

    def _parts(self) -> tuple[list[tk.Widget], list[tk.Widget]]:
        before = [self.icon_label] if self.icon_label is not None else []
        after = [self.suffix_label] if self.suffix_label.cget("text") else []
        if self.prefix_label.cget("text"):
            before.append(self.prefix_label)
        if self._can_clear and self.variable.get() and self.state == "normal":
            after.append(self.clear_button)
        return before, after

    def _dress(self, palette: dict[str, str], field: str, ink: str, muted: str) -> None:
        super()._dress(palette, field, ink, muted)
        for label in (self.prefix_label, self.suffix_label):
            label.configure(background=field, foreground=muted, font=self.entry.cget("font"))
        for icon in (self.icon_label, self.clear_button):
            if icon is not None:
                icon.paint(field, muted, ink)

    def _text_changed(self) -> None:
        self._arrange()
        self._changed()

    def clear(self) -> None:
        """Empty the field and put the cursor in it."""
        self.variable.set("")
        self.entry.focus_set()

    @property
    def value(self) -> str:
        return str(self.variable.get())

    @value.setter
    def value(self, text: Any) -> None:
        self.variable.set("" if text is None else str(text))


class NumberEntry(fieldbox.FieldBox):
    """A field that holds a number (see ``input.NumberBehaviour`` for how typing behaves). It has the red outline while
    it is left with text that is no number or a number outside the range."""

    posts_on_exit = True  # bound to a record, what is typed is stored when the field is left, not on every key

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
        arithmetic: bool = False,
        base: int = 10,
        units: Mapping[str, Any] | None = None,
        unit: str = "",
        **options: Any,
    ) -> None:
        super().__init__(master, state=state, **options)
        self._variable = tk.StringVar(self)
        self._make_entry(self._variable, justify=justify)
        self._behaviour = input.attach_number(
            self.entry, mode=mode, minimum=_decimal_or_none(minimum), maximum=_decimal_or_none(maximum),
            decimals=decimals, thousands=bool(thousands), symbol=symbol,
            arithmetic=arithmetic, base=base, units=units, unit=unit,
        )
        self.tkrad_problem = self._behaviour.problem  # the validator asks the field
        self._behaviour.set(value if value != "" else None)
        self._wrong = False
        look.trace(self, self._variable, self._text_changed)
        if placeholder:
            input.attach_placeholder(self.entry, placeholder)
        self._finish()

    def _is_invalid(self) -> bool:
        self._wrong = not self._entry_focus and self._behaviour.problem() != ""
        return self._wrong or super()._is_invalid()

    def _text_changed(self) -> None:
        if self._wrong != (not self._entry_focus and self._behaviour.problem() != ""):
            self.restyle()
        self._changed()

    @property
    def value(self) -> int | Decimal | None:
        """An int (whole-number field) or a Decimal; None for an empty field or text that is not a number."""
        return self._behaviour.value

    @value.setter
    def value(self, number: Any) -> None:
        self._behaviour.set(number)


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


class _InnerButton(press.Button):
    """The button at the end of a field. The field has a key for it, so Tab does not stop at it."""

    focusable = False


class PickerField(fieldbox.FieldBox):
    """An entry and a button that opens the standard dialog; ``value`` is what the dialog chose. F4 and Alt+Down open
    the dialog too."""

    ICONS = {"file": "file", "save": "save", "folder": "folder"}

    def __init__(
        self,
        master: tk.Misc,
        mode: str = "file",
        value: str = "",
        placeholder: str = "",
        title: str = "",
        file_types: str = "",
        button_text: str = "",
        state: str = "normal",
        **options: Any,
    ) -> None:
        if mode not in PICKER_MODES:
            raise ValueError(f"mode must be one of {', '.join(PICKER_MODES)}, not {mode!r}")
        parse_filetypes(file_types)
        super().__init__(master, state=state, **options)
        self.mode, self.title, self.file_types = mode, title, file_types
        self.variable = tk.StringVar(self, value=value)
        self._make_entry(self.variable)
        self.icon_label = fieldbox.FieldIcon(self, self.ICONS[mode]) if mode in self.ICONS else None
        self.sample = tk.Label(self, text="Aa", borderwidth=0, padx=0, pady=0) if mode == "font" else None
        self.swatch = tk.Label(self, borderwidth=0, padx=0, pady=0) if mode == "color" else None
        self.swatch_colour = ""  # what the swatch shows; empty while the text is no colour
        for part in (self.sample, self.swatch):
            if part is not None:
                part.bind("<Button-1>", lambda _event: self.entry.focus_set())
        self.button = _InnerButton(self, button_text or ("Browse" if mode in self.ICONS else "Choose"), self.choose, kind="soft", size="sm")
        for key in ("<F4>", "<Alt-Down>"):
            self.entry.bind(key, self._key_choose)
        look.trace(self, self.variable, self._text_changed)
        if placeholder:
            input.attach_placeholder(self.entry, placeholder)
        self._finish()

    def _parts(self) -> tuple[list[tk.Widget], list[tk.Widget]]:
        return [part for part in (self.icon_label, self.sample, self.swatch) if part is not None], [self.button]

    def _margin(self, piece: tk.Widget) -> int:
        return 3 if piece is self.button else fieldbox.EDGE

    def _apply_enabled(self) -> None:
        self.button.configure(state="normal" if self.state == "normal" else "disabled")
        super()._apply_enabled()

    def _dress(self, palette: dict[str, str], field: str, ink: str, muted: str) -> None:
        super()._dress(palette, field, ink, muted)
        if self.icon_label is not None:
            self.icon_label.paint(field, muted, muted)
        if self.sample is not None:
            self.sample.configure(background=field, foreground=muted, font=look.font(self, weight="bold"))
        if self.swatch is not None:
            self.swatch_colour = self.value if _is_colour(self, self.value) else ""
            self._swatch_image = paint.box(self, self.px(18), self.px(18), self.px(5), self.swatch_colour or field, palette["border"], self.px(1))
            self.swatch.configure(background=field, image=self._swatch_image)
        self.button.invalidate()

    def _text_changed(self) -> None:
        if self.swatch is not None:
            self.restyle()
        self._changed()

    def _key_choose(self, _event: tk.Event) -> str:
        if self.state == "normal":
            self.choose()
        return "break"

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
            if _is_colour(self, current):
                options["color"] = current
            return str(colorchooser.askcolor(**options)[1] or "")
        return ask_font(self, current, self.title)

    @property
    def value(self) -> str:
        return str(self.variable.get())

    @value.setter
    def value(self, text: Any) -> None:
        self.variable.set("" if text is None else str(text))


def _is_colour(widget: tk.Misc, text: str) -> bool:
    try:
        widget.winfo_rgb(text)
    except tk.TclError:
        return False
    return bool(text)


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
    window.configure(background=look.colours(widget)["window"])
    families = sorted(set(tkfont.families(widget)))
    space = look.px(widget, 16)
    panel = fieldbox.ListPanel(window, rows=families, width=look.px(widget, 300), height=look.px(widget, 10 * fieldbox.ROW))
    panel.pack(fill="both", expand=True, padx=space, pady=(space, space // 2))
    foot = tk.Frame(window, background=window.cget("background"))
    foot.pack(fill="x", padx=space, pady=(0, space))
    size = NumberEntry(foot, mode="integer", value=12, minimum=6, maximum=72, width=4)
    size.pack(side="left")
    if current:
        parts = widget.tk.splitlist(current)
        if parts[0] in families:
            panel.rows.chosen = [families.index(parts[0])]
            panel.rows.current = families.index(parts[0])
            panel.rows.see(panel.rows.current)
        if len(parts) > 1 and parts[1].isdigit():
            size.value = parts[1]
    answer: list[str] = []
    finished = tk.BooleanVar(window, value=False)

    def accept() -> None:
        if panel.rows.chosen:
            answer.append(font_description(families[panel.rows.chosen[0]], int(size.value or 12)))
        finished.set(True)

    press.Button(foot, "Choose", accept, kind="accent").pack(side="right")
    press.Button(foot, "Cancel", lambda: finished.set(True)).pack(side="right", padx=(0, space // 2))
    window.bind("<Return>", lambda _event: accept())
    window.bind("<Escape>", lambda _event: finished.set(True))
    window.protocol("WM_DELETE_WINDOW", lambda: finished.set(True))
    panel.rows.focus_set()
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
    if len(keysym) > 1 and not re.fullmatch(r"\w+", keysym, re.ASCII):
        raise ValueError(f"{shortcut!r} is not a shortcut such as Ctrl+Shift+S")
    if len(keysym) == 1 and keysym.isdigit():
        keysym = f"Key-{keysym}"  # a bare digit is a mouse button in a Tk sequence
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
    modifiers = [part for part in match.group(1).split("-") if part and part not in {"Key", "KeyPress"}]
    if any(part not in reverse for part in modifiers):
        raise ValueError(f"{sequence!r} has a modifier a shortcut cannot hold")
    keysym = match.group(2)
    key = KEY_NAMES.get(keysym, keysym.upper() if len(keysym) == 1 else keysym)
    ordered = [short for short, tk_name in MODIFIER_NAMES if tk_name in modifiers or (short == "Shift" and keysym.isupper() and len(keysym) == 1)]
    return "+".join([*ordered, key])


class ShortcutEntry(fieldbox.FieldBox):
    """Press the keys of a shortcut; the field shows them. Backspace or Delete alone clears it."""

    def __init__(self, master: tk.Misc, value: str = "", placeholder: str = "Press the keys", state: str = "normal", **options: Any) -> None:
        super().__init__(master, state=state, **options)
        self._variable = tk.StringVar(self)
        self._make_entry(self._variable)
        self.clear_button = fieldbox.FieldIcon(self, "close", self.clear)
        self.value = value
        self.entry.bind("<KeyPress>", self._record)
        for sequence in ("<<Paste>>", "<<Cut>>", "<Button-3>"):
            self.entry.bind(sequence, lambda _event: "break")
        if placeholder:
            input.attach_placeholder(self.entry, placeholder)
        look.trace(self, self._variable, self._text_changed)
        self._finish()

    def _parts(self) -> tuple[list[tk.Widget], list[tk.Widget]]:
        return [], [self.clear_button] if self.value and self.state == "normal" else []

    def _dress(self, palette: dict[str, str], field: str, ink: str, muted: str) -> None:
        super()._dress(palette, field, ink, muted)
        self.clear_button.paint(field, muted, ink)

    def _text_changed(self) -> None:
        self._arrange()
        self._changed()

    def clear(self) -> None:
        """Take the shortcut away and wait for a new one."""
        self._variable.set("")
        self.entry.focus_set()

    def _record(self, event: tk.Event) -> str | None:
        if self.state == "normal":
            found = shortcut_from_event(int(event.state), str(event.keysym), str(self.tk.call("tk", "windowingsystem")))
            if found is not None:
                self._variable.set(found)
                return "break"
        # Tab still moves to the next control; every other key that is no shortcut is swallowed, so nothing is typed.
        return None if str(event.keysym) in {"Tab", "ISO_Left_Tab"} else "break"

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
