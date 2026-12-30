"""PreferencesDialog: the settings of a program in one window, with a search. Standard library only.

    store = settings.Settings(root, app_name="Notes", keys=[
        {"name": "autosave", "type": "bool", "default": True}, {"name": "size", "type": "int", "default": 12}])
    PreferencesDialog(root, store, [
        Category("Editor", [Setting("autosave", "Save by itself"), Setting("size", "Text size", minimum=6, maximum=40)]),
    ]).execute()

Categories stand in a list at the side; each is a page of rows with a title, a description and a control. The values are
those of a ``settings.Settings``. With ``instant=True`` a change is stored at once (a text or number when the field is
left or Enter is pressed); with ``instant=False`` the window has OK, Cancel and Apply and nothing is stored before.
A value that is refused is said under its row and is never stored.

The box above the categories searches the titles, descriptions, keywords, choices and headings of every setting. Choosing
a result goes to its row. Keys: Tab goes through the controls, Down leaves the search box for the results, Enter in the
search box goes to the first one, Escape empties the box and then closes the window (in the OK and Cancel form it
discards).
"""

from __future__ import annotations

import copy
import tkinter as tk
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from tkinter import ttk
from typing import Any

from . import buttons as buttons
from . import choosers as choosers
from . import dialogs as dialogs
from . import fields as fields
from . import input as inputs
from . import look as look
from . import navigation as navigation
from . import pickers as pickers
from . import press as press
from . import scroll as scroll
from . import search as searching
from . import settings as settings_api

KINDS = ("switch", "choice", "text", "number", "colour", "font", "shortcut", "custom")
STORED = {"switch": ("bool",), "text": ("text",), "number": ("int", "float"), "colour": ("text",), "font": ("json",), "shortcut": ("text",)}
WIDTH, HEIGHT = 820, 560
SIDE = 220
WRAP = 270  # design pixels of a description before it breaks
MAX_DECIMALS = 10


@dataclass
class Setting:
    """One row. ``key`` names a key of the settings. ``kind`` is switch, choice, text, number, colour, font, shortcut or
    custom; empty takes it from the type of the key (``choice`` when there are choices, ``custom`` with a widget).
    ``choices`` are values, or pairs of a value and its words. ``check(value)`` returns a message for a value that is not
    allowed, or nothing. ``widget(master)`` makes a custom control, which has a ``value`` and ``watch(callback)``.
    ``decimals`` is how many places a number of type float shows and takes."""

    key: str
    title: str
    kind: str = ""
    description: str = ""
    choices: Sequence[Any] = ()
    minimum: float | None = None
    maximum: float | None = None
    check: Callable[[Any], str | None] | None = None
    widget: Callable[[tk.Misc], Any] | None = None
    keywords: str = ""
    decimals: int = 2

    def __post_init__(self) -> None:
        if not isinstance(self.key, str) or not self.key:
            raise ValueError(f"a setting needs a key, not {self.key!r}")
        if not isinstance(self.title, str) or not self.title.strip():
            raise ValueError(f"the setting {self.key!r} needs a title")
        if self.kind and self.kind not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}, not {self.kind!r}")
        if isinstance(self.decimals, bool) or not isinstance(self.decimals, int) or not 0 <= self.decimals <= MAX_DECIMALS:
            raise ValueError(f"decimals must be a whole number from 0 to {MAX_DECIMALS}, not {self.decimals!r}")
        if isinstance(self.choices, str):
            raise ValueError(f"choices must be a list, not {self.choices!r}")
        for name in ("check", "widget"):
            if getattr(self, name) is not None and not callable(getattr(self, name)):
                raise ValueError(f"{name} must be a function, not {getattr(self, name)!r}")

    @property
    def pairs(self) -> list[tuple[Any, str]]:
        """The choices as pairs of a value and its words."""
        return [(item[0], str(item[1])) if isinstance(item, tuple) and len(item) == 2 else (item, str(item)) for item in self.choices]


@dataclass
class Category:
    """A page: its ``title``, its ``settings`` with a plain text between them as a heading, and an ``icon``."""

    title: str
    settings: Sequence[Setting | str] = field(default_factory=list)
    icon: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.title, str) or not self.title.strip():
            raise ValueError(f"a category needs a title, not {self.title!r}")
        if isinstance(self.settings, str) or not all(isinstance(item, Setting | str) for item in self.settings):
            raise ValueError(f"the settings of {self.title!r} must be Setting objects and headings")


def _resolve(spec: Setting, store: settings_api.Settings) -> str:
    """The kind of a setting, checked against the key it stands for."""
    if spec.key not in store.keys:
        raise ValueError(f"the settings have no key {spec.key!r}")
    stored = store.keys[spec.key][0]
    kind = spec.kind or ("custom" if spec.widget else "choice" if spec.choices else {"bool": "switch", "int": "number", "float": "number", "text": "text"}.get(stored, ""))
    if not kind:
        raise ValueError(f"the setting {spec.key!r} holds {stored} data: give it a kind or a widget")
    if kind in STORED and stored not in STORED[kind]:
        raise ValueError(f"a {kind} setting needs a key of type {' or '.join(STORED[kind])}, and {spec.key!r} is {stored}")
    if kind == "custom" and spec.widget is None:
        raise ValueError(f"the setting {spec.key!r} is custom but has no widget")
    if kind == "choice":
        if not spec.choices:
            raise ValueError(f"the choice {spec.key!r} has no choices")
        words = [text for _value, text in spec.pairs]
        if len(set(words)) != len(words):
            raise ValueError(f"the choices of {spec.key!r} must have different words")
        for value, _text in spec.pairs:
            settings_api.convert(stored, value, spec.key)
    return kind


# -- the controls ---------------------------------------------------------------------------------------------


class _Control:
    """A control of one row behind one face: ``show`` a stored value, ``read`` the typed one, and ``changed``.

    ``typed`` controls are stored when they are left, the others when they change."""

    typed = False

    def __init__(self, widget: tk.Misc, spec: Setting) -> None:
        self.widget, self.spec = widget, spec
        self.changed: Callable[[], None] = lambda: None

    def show(self, value: Any) -> None:
        self.widget.value = value  # type: ignore[attr-defined]

    def read(self) -> Any:
        return self.widget.value  # type: ignore[attr-defined]

    def watch(self) -> None:
        self.widget.watch(lambda: self.changed())  # type: ignore[attr-defined]

    def focus(self) -> None:
        self.widget.focus_set()

    def enable(self, enabled: bool) -> None:
        self.widget.set_enabled(enabled)  # type: ignore[attr-defined]


class _TextControl(_Control):
    typed = True

    def __init__(self, master: tk.Misc, spec: Setting) -> None:
        super().__init__(fields.LabeledEntry(master, clear_button=False, width=look.px(master, 24)), spec)
        self.watch()


class _NumberControl(_Control):
    typed = True

    def __init__(self, master: tk.Misc, spec: Setting, whole: bool) -> None:
        self.whole = whole
        options: dict[str, Any] = {"minimum": "" if spec.minimum is None else spec.minimum, "maximum": "" if spec.maximum is None else spec.maximum}
        super().__init__(fields.NumberEntry(master, mode="integer" if whole else "decimal", decimals=spec.decimals, width=look.px(master, 12), **options), spec)
        self.watch()

    def read(self) -> Any:
        problem = self.widget.tkrad_problem()  # type: ignore[attr-defined]
        value = self.widget.value  # type: ignore[attr-defined]
        if problem:
            raise ValueError(problem)
        if value is None:
            raise ValueError(inputs.NOT_A_NUMBER_MESSAGE)
        return int(value) if self.whole else float(value)


class _SwitchControl(_Control):
    def __init__(self, master: tk.Misc, spec: Setting) -> None:
        super().__init__(buttons.Switch(master), spec)
        self.watch()


class _ChoiceControl(_Control):
    def __init__(self, master: tk.Misc, spec: Setting) -> None:
        self.pairs = spec.pairs
        box = ttk.Combobox(master, values=[text for _value, text in self.pairs], state="readonly", width=22)
        super().__init__(box, spec)
        box.bind("<<ComboboxSelected>>", lambda _event: self.changed())

    def show(self, value: Any) -> None:
        for number, (choice, _text) in enumerate(self.pairs):
            if choice == value and isinstance(choice, bool) == isinstance(value, bool):
                self.widget.current(number)  # type: ignore[attr-defined]
                return
        raise ValueError(f"{value!r} is not one of the choices")

    def read(self) -> Any:
        number = self.widget.current()  # type: ignore[attr-defined]
        return self.pairs[number][0]

    def enable(self, enabled: bool) -> None:
        self.widget.configure(state="readonly" if enabled else "disabled")  # type: ignore[call-arg]


class _ColourControl(_Control):
    def __init__(self, master: tk.Misc, spec: Setting) -> None:
        super().__init__(pickers.ColorField(master), spec)
        self.watch()


class _ShortcutControl(_Control):
    def __init__(self, master: tk.Misc, spec: Setting) -> None:
        super().__init__(fields.ShortcutEntry(master), spec)
        self.watch()


class _FontControl(_Control):
    """A button that says the font and opens the font dialog."""

    def __init__(self, master: tk.Misc, spec: Setting) -> None:
        self.font: list[Any] = []
        super().__init__(press.Button(master, "Choose a font", command=self.choose), spec)

    def choose(self) -> None:
        found = choosers.FontDialog(self.widget.winfo_toplevel(), initialfont=tuple(self.font) if self.font else "").execute()
        if found is not None and look.alive(self.widget):
            self.show(list(found))
            self.changed()

    def show(self, value: Any) -> None:
        if not (isinstance(value, list | tuple) and len(value) >= 2 and isinstance(value[0], str) and isinstance(value[1], int)
                and all(isinstance(style, str) for style in value[2:])):
            raise ValueError(f"{value!r} is not a font: a family, a size and styles")
        self.font = list(value)
        self.widget.text = " ".join(str(part) for part in self.font)  # type: ignore[attr-defined]

    def read(self) -> Any:
        return list(self.font)

    def watch(self) -> None:
        """The dialog says when the font changed."""


class _CustomControl(_Control):
    def __init__(self, master: tk.Misc, spec: Setting) -> None:
        assert spec.widget is not None
        made = spec.widget(master)
        if not (isinstance(made, tk.Misc) and hasattr(made, "value") and callable(getattr(made, "watch", None))):
            raise ValueError(f"the widget of {spec.key!r} must be a widget with a value and watch(callback), not {made!r}")
        super().__init__(made, spec)
        self.watch()

    def enable(self, enabled: bool) -> None:
        if hasattr(self.widget, "set_enabled"):
            self.widget.set_enabled(enabled)


class _Row:
    """The words of a setting, its control and the message under them."""

    def __init__(self, page: tk.Misc, spec: Setting, kind: str, stored: str) -> None:
        px = lambda value: look.px(page, value)  # noqa: E731
        self.frame = ttk.Frame(page)
        self.frame.columnconfigure(1, weight=1)
        self.mark = tk.Frame(self.frame, width=px(3), borderwidth=0)
        self.mark.grid(row=0, column=0, rowspan=3, sticky="ns", padx=(0, px(9)))
        words = ttk.Frame(self.frame)
        words.grid(row=0, column=1, sticky="w")
        ttk.Label(words, text=spec.title, wraplength=px(WRAP), justify="left").pack(anchor="w")
        self.description: ttk.Label | None = None
        if spec.description:
            self.description = ttk.Label(words, text=spec.description, wraplength=px(WRAP), justify="left")
            self.description.pack(anchor="w")
        makers: dict[str, Callable[[], _Control]] = {
            "switch": lambda: _SwitchControl(self.frame, spec), "choice": lambda: _ChoiceControl(self.frame, spec),
            "text": lambda: _TextControl(self.frame, spec), "number": lambda: _NumberControl(self.frame, spec, stored == "int"),
            "colour": lambda: _ColourControl(self.frame, spec), "font": lambda: _FontControl(self.frame, spec),
            "shortcut": lambda: _ShortcutControl(self.frame, spec), "custom": lambda: _CustomControl(self.frame, spec),
        }
        self.control = makers[kind]()
        self.control.widget.grid(row=0, column=2, sticky="e", padx=(px(16), 0))
        self.error = ttk.Label(self.frame, foreground=look.colours(page)["danger"], wraplength=px(WRAP + 200), justify="left")
        self.error.grid(row=1, column=1, columnspan=2, sticky="w")
        self.error.grid_remove()
        self.dirty = False  # typed or chosen, and not yet taken
        self.targeted = False

    def say(self, message: str) -> None:
        self.error.configure(text=message)
        if message:
            self.error.grid()
        else:
            self.error.grid_remove()
        invalid = bool(message)
        widget = self.control.widget
        if hasattr(widget, "invalid") and not isinstance(self.control, _NumberControl):
            widget.invalid = invalid

    @property
    def message(self) -> str:
        return str(self.error.cget("text"))

    def paint(self, palette: dict[str, str]) -> None:
        self.mark.configure(background=palette["accent" if self.targeted else "window"])
        self.error.configure(foreground=palette["danger"])
        if self.description is not None:
            self.description.configure(foreground=palette["text_muted"])


# -- the window -----------------------------------------------------------------------------------------------


class _Window(dialogs._Modal):
    """The window of one showing of the dialog."""

    def __init__(self, dialog: PreferencesDialog) -> None:
        super().__init__(dialog.master, dialog.title)
        self.dialog = dialog
        self.store = dialog.store
        self.rows: dict[str, _Row] = {}
        self.pages: dict[str, ttk.Frame] = {}
        self.pending: dict[str, Any] = {}  # values not stored yet, in the OK and Cancel form
        self.results: list[str] = []  # the keys that the search shows
        self.current = ""
        self.applied = False
        self.resizable(True, True)
        px = self.px
        self.body.configure(width=px(WIDTH), height=px(HEIGHT), padding=px(16))
        self.body.pack_propagate(False)
        self.minsize(px(640), px(400))
        row = self.button_row()
        if dialog.instant:
            self.button(row, "Close", self.close_window, "Accent.TButton")
        else:
            self.apply_button = self.button(row, "Apply", self.apply)
            self.button(row, "Cancel", self.discard)
            self.button(row, "OK", self.accept, "Accent.TButton")
        self.restore_button = ttk.Button(row, text="Restore defaults", command=lambda: self.restore(self.current))
        self.restore_button.pack(side="left")
        for button in row.winfo_children():  # or the window's Return would accept, also on Cancel
            for key in ("<Return>", "<KP_Enter>"):
                button.bind(key, lambda _event, button=button: (button.invoke(), "break")[1])
        side = ttk.Frame(self.body)
        side.pack(side="left", fill="y", padx=(0, px(16)))
        self.search_box = searching.SearchBox(side, placeholder="Search settings", search_on="change", delay=120, width=px(SIDE))
        self.search_box.pack(side="top", fill="x", pady=(0, px(8)))
        self.search_box.on_search = self.filter
        self.sidebar = navigation.Sidebar(side, items=self._categories(), width=SIDE, collapsible=False)
        self.sidebar.pack(side="top", fill="both", expand=True)
        self.sidebar.on_select = self._chosen
        right = ttk.Frame(self.body)
        right.pack(side="left", fill="both", expand=True)
        self.heading_label = self.heading(right, "")
        self.heading_label.pack(side="top", anchor="w", padx=px(12), pady=(0, px(8)))
        self.scroller = scroll.ScrollFrame(right, fit_width=True)
        self.scroller.pack(side="top", fill="both", expand=True)
        self.search_box.entry.bind("<Down>", self._to_results)
        for key in ("<Return>", "<KP_Enter>"):
            self.search_box.entry.bind(key, self._first_result)
        self.bind("<Escape>", lambda _event: self.close_window() if dialog.instant else self.discard())
        if not dialog.instant:
            for key in ("<Return>", "<KP_Enter>"):
                self.bind(key, lambda _event: self.accept())
        self.protocol("WM_DELETE_WINDOW", self.close_window if dialog.instant else self.discard)
        self.first_focus = self.search_box.entry
        self._update_buttons()
        self.show_category(dialog.categories[0].title)

    def _categories(self) -> list[navigation.NavItem]:
        return [navigation.NavItem(category.title, icon=category.icon) for category in self.dialog.categories]

    def _restyle(self) -> None:
        super()._restyle()
        palette = look.colours(self)
        for row in getattr(self, "rows", {}).values():
            row.paint(palette)

    # -- pages ------------------------------------------------------------------------------------------------

    def _build(self, category: Category) -> ttk.Frame:
        px = self.px
        page = ttk.Frame(self.scroller.body, padding=(px(0), 0, px(12), px(8)))
        for item in category.settings:
            if isinstance(item, str):
                ttk.Label(page, text=item, font=look.font(self, weight="bold")).pack(anchor="w", padx=px(12), pady=(px(12), px(4)))
                continue
            row = _Row(page, item, self.dialog.kinds[item.key], self.store.keys[item.key][0])
            row.frame.pack(fill="x", pady=px(6))
            self.rows[item.key] = row
            self._load(row, self.pending.get(item.key, self.store[item.key]))
            row.control.changed = lambda row=row: self._changed(row)
            if row.control.typed:
                entry = row.control.widget.entry  # type: ignore[attr-defined]
                entry.bind("<FocusOut>", lambda _event, row=row: self._commit(row), add="+")
                for key in ("<Return>", "<KP_Enter>"):
                    entry.bind(key, lambda _event, row=row: self._commit(row), add="+")
            row.paint(look.colours(self))
        return page

    def _load(self, row: _Row, value: Any) -> None:
        """Put a stored value into its control; one that the control cannot show is said under the row."""
        row.control.changed = lambda: None
        try:
            row.control.show(copy.deepcopy(value))  # a custom control may change the list it is given
        except (ValueError, TypeError, tk.TclError) as error:
            try:
                row.control.show(copy.deepcopy(self.store.keys[row.control.spec.key][1]))
            except (ValueError, TypeError, tk.TclError):
                pass  # the default does not suit either: the control stays empty
            row.say(f"The saved value cannot be used: {error}")
        else:
            row.say("")
        row.dirty = False

    def show_category(self, title: str) -> None:
        category = next((item for item in self.dialog.categories if item.title == title), None)
        if category is None:
            raise ValueError(f"there is no category {title!r}")
        if self.current and self.current != title:
            self.pages[self.current].pack_forget()
        if title not in self.pages:
            self.pages[title] = self._build(category)
        self.pages[title].pack(fill="x", anchor="n")
        self.current = title
        self.heading_label.configure(text=title)
        if not self.results:
            self.sidebar.value = title
        self.scroller.refresh()
        self.scroller.canvas.yview_moveto(0)

    def show_setting(self, key: str) -> None:
        """Go to a row: its page, scrolled to it, marked and with the keyboard."""
        category = self.dialog.category_of(key)
        self.show_category(category)
        palette = look.colours(self)
        for name, row in self.rows.items():
            row.targeted = name == key
            row.paint(palette)
        self.scroller.refresh()
        self.scroller.see(self.rows[key].frame)
        if self.results and key in self.results:
            self.sidebar.value = key
        self.rows[key].control.focus()

    # -- search -----------------------------------------------------------------------------------------------

    def filter(self, text: str) -> None:
        """Show the settings that have every word of ``text`` in the list at the side, or the categories for no words."""
        self.results = self.dialog.search(text)
        if not text.strip():
            self.sidebar.items = self._categories()
            self.sidebar.value = self.current
            return
        items: list[Any] = []
        last = ""
        for key in self.results:
            category = self.dialog.category_of(key)
            if category != last:
                items.append(category)
                last = category
            items.append(navigation.NavItem(key, self.dialog.specs[key].title))
        self.sidebar.items = items or ["Nothing found"]

    def _chosen(self, value: str) -> None:
        if value in self.dialog.specs and self.results:
            self.show_setting(value)
        else:
            self.show_category(value)

    def _to_results(self, _event: tk.Event) -> str:
        self.sidebar.list.focus_set()
        return "break"

    def _first_result(self, _event: tk.Event) -> str:
        self.search_box.search()
        if self.results:
            self.show_setting(self.results[0])
        return "break"

    # -- values -----------------------------------------------------------------------------------------------

    def _value(self, row: _Row) -> tuple[bool, Any]:
        """The value of a row as the store takes it, checked; (False, None) with a message under the row otherwise."""
        spec = row.control.spec
        try:
            value = settings_api.convert(self.store.keys[spec.key][0], row.control.read(), spec.key)
        except (ValueError, TypeError) as error:
            row.say(str(error))
            return False, None
        if spec.check is not None:
            try:
                wrong = spec.check(value)
            except ValueError as error:
                wrong = str(error)
            except Exception as error:  # noqa: BLE001 - the program's check failed: report it, and do not store
                self._root().report_callback_exception(type(error), error, error.__traceback__)
                wrong = "This value could not be checked."
            if wrong:
                row.say(str(wrong))
                return False, None
        row.say("")
        return True, value

    def _changed(self, row: _Row) -> None:
        row.dirty = True
        if row.control.typed:
            row.say("")  # judged when the field is left
            if not self.dialog.instant:
                self._update_buttons()
            return
        self._commit(row)

    def _commit(self, row: _Row) -> bool:
        """Take what a row holds: store it, or keep it until OK or Apply. False when it is refused."""
        if self._closed:
            return True  # an entry that loses the keyboard while the window goes: nothing is taken any more
        if not row.dirty:
            return not row.message
        good, value = self._value(row)
        key = row.control.spec.key
        if not good:
            self.pending.pop(key, None)
            self._update_buttons()
            return False
        row.dirty = False
        if self.dialog.instant:
            self.store.set(key, value)
        elif value == self.store[key] and type(value) is type(self.store[key]):
            self.pending.pop(key, None)
        else:
            self.pending[key] = value
        if look.alive(self):
            self._update_buttons()
        return True

    def _update_buttons(self) -> None:
        if not self.dialog.instant:
            waiting = bool(self.pending) or any(row.dirty for row in self.rows.values())
            self.apply_button.state(["!disabled" if waiting else "disabled"])

    def _commit_all(self) -> str:
        """Commit every row that was edited; the key of the first one that is refused, or an empty text."""
        for key, row in list(self.rows.items()):
            if row.dirty and not self._commit(row):
                return key
            if not look.alive(self):
                break
        return ""

    def apply(self) -> bool:
        wrong = self._commit_all()
        if wrong:
            self.show_setting(wrong)
            return False
        if not self.dialog.instant:
            pending, self.pending = self.pending, {}
            for key, value in pending.items():
                self.store.set(key, value)
                self.applied = True
            if look.alive(self):
                self._update_buttons()
        return True

    def accept(self) -> None:
        if self.apply() and look.alive(self):
            self.dismiss()

    def discard(self) -> None:
        self.pending.clear()
        self.dismiss()

    def close_window(self) -> None:
        """Close in the instant form: what was typed is stored, and a refused value is left as it was."""
        self._commit_all()
        if look.alive(self):
            self.dismiss()

    def restore(self, title: str) -> None:
        """The settings of a page back to their defaults."""
        for item in next(category for category in self.dialog.categories if category.title == title).settings:
            if isinstance(item, str):
                continue
            row = self.rows[item.key]
            self._load(row, self.store.keys[item.key][1])
            row.control.changed = lambda row=row: self._changed(row)
            if not row.message:
                row.dirty = True
                self._commit(row)


class PreferencesDialog:
    """The preferences window of a program. ``categories`` are ``Category`` objects; ``store`` is the
    ``settings.Settings`` that holds the values. ``instant`` stores a change at once; without it the window has OK, Cancel
    and Apply."""

    def __init__(self, master: tk.Misc, store: settings_api.Settings, categories: Sequence[Category], title: str = "Preferences",
                 instant: bool = True) -> None:
        if not isinstance(store, settings_api.Settings):
            raise ValueError(f"store must be a settings.Settings, not {store!r}")
        if isinstance(categories, str) or not categories or not all(isinstance(item, Category) for item in categories):
            raise ValueError("categories must be one or more Category objects")
        self.master, self.store, self.categories = master, store, list(categories)
        self.title, self.instant = str(title), bool(instant)
        self.specs: dict[str, Setting] = {}
        self.kinds: dict[str, str] = {}
        self._homes: dict[str, str] = {}
        self._words: dict[str, str] = {}
        titles = [category.title for category in self.categories]
        if len(set(titles)) != len(titles):
            raise ValueError("categories must have different titles")
        for category in self.categories:
            navigation.nav_items([navigation.NavItem(category.title, icon=category.icon)])  # an unknown icon is said now
            heading = ""
            for item in category.settings:
                if isinstance(item, str):
                    heading = item
                    continue
                if item.key in self.specs:
                    raise ValueError(f"the setting {item.key!r} appears twice")
                if item.key in titles:
                    raise ValueError(f"a setting and a category are both called {item.key!r}")
                self.kinds[item.key] = _resolve(item, store)
                self.specs[item.key], self._homes[item.key] = item, category.title
                words = [item.title, item.description, item.keywords, category.title, heading, *(text for _value, text in item.pairs)]
                self._words[item.key] = " ".join(words).casefold()
        self.window: _Window | None = None

    @property
    def is_open(self) -> bool:
        return self.window is not None and look.alive(self.window) and not self.window._closed

    def show(self, setting: str = "") -> None:
        """Open the window, at the row of ``setting`` if given, and go on without waiting."""
        if setting and setting not in self.specs:
            raise ValueError(f"there is no setting {setting!r}")
        if not self.is_open:
            self.window = _Window(self)
            self.window.popup()
        assert self.window is not None
        self.window.lift()
        if setting:
            self.window.show_setting(setting)

    def execute(self, setting: str = "") -> bool:
        """Open the window and wait until it is closed. True when a value was stored with OK or Apply; in the instant
        form True when one differs from before."""
        before = {key: self.store[key] for key in self.specs}
        self.show(setting)
        window = self.window
        assert window is not None
        window.wait_window()
        return window.applied or (self.instant and any(self.store[key] != value for key, value in before.items()))

    def close(self) -> None:
        """Close the window as its Close or Cancel button does."""
        if self.is_open:
            assert self.window is not None
            self.window.close_window() if self.instant else self.window.discard()

    def category_of(self, key: str) -> str:
        """The title of the category of a setting."""
        if key not in self._homes:
            raise ValueError(f"there is no setting {key!r}")
        return self._homes[key]

    def search(self, text: str) -> list[str]:
        """The keys of the settings that have every word of ``text``, in the order of the pages; none for no words."""
        words = str(text).casefold().split()
        return [key for key, found in self._words.items() if all(word in found for word in words)] if words else []

    def _open_window(self) -> _Window:
        if not self.is_open:
            raise RuntimeError("the preferences window is not open")
        assert self.window is not None
        return self.window

    def show_category(self, title: str) -> None:
        """Show the page of a category in the open window."""
        self._open_window().show_category(title)

    def show_setting(self, key: str) -> None:
        """Show the row of a setting in the open window and give its control the keyboard."""
        self.category_of(key)
        self._open_window().show_setting(key)

    def control(self, key: str) -> Any:
        """The widget of a setting in the open window, or None while its page was not shown yet."""
        row = self._open_window().rows.get(key)
        return None if row is None else row.control.widget

    def error(self, key: str) -> str:
        """The message under a row, empty when there is none."""
        row = self._open_window().rows.get(key)
        return "" if row is None else row.message

    def apply(self) -> bool:
        """Store what is waiting, as the Apply button does; False when a value is refused (its row is then shown)."""
        return self._open_window().apply()

    def ok(self) -> None:
        """``apply`` and close, as the OK button does."""
        self._open_window().accept()

    def cancel(self) -> None:
        """Close and drop what is waiting."""
        self._open_window().discard()

    def restore_defaults(self, category: str = "") -> None:
        """Set the values of a category, the shown one without a name, to their defaults."""
        window = self._open_window()
        title = category or window.current
        current = window.current
        window.show_category(title)
        window.restore(title)
        window.show_category(current)


__all__ = ["Category", "KINDS", "PreferencesDialog", "Setting"]
