"""PreferencesDialog: the rows, what is stored and when, validation, search, defaults, keys and clean closing."""

from __future__ import annotations

import gc
import json
import tkinter as tk
import weakref
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tkraft import choosers, fields, look, settings, theme
from tkraft.preferences import Category, PreferencesDialog, Setting

KEYS = [
    {"name": "autosave", "type": "bool", "default": True}, {"name": "size", "type": "int", "default": 12},
    {"name": "zoom", "type": "float", "default": 1.5}, {"name": "author", "type": "text", "default": "Ada"},
    {"name": "mode", "type": "text", "default": "light"}, {"name": "accent", "type": "text", "default": "#2563eb"},
    {"name": "face", "type": "json", "default": ["Helvetica", 11]}, {"name": "save_keys", "type": "text", "default": "Ctrl+S"},
    {"name": "lists", "type": "json", "default": ["Draft"]},
]


def categories() -> list[Category]:
    return [
        Category("Editor", ["Saving", Setting("autosave", "Save by itself", description="A moment after typing stops."), Setting("author", "Your name"),
                            "Reading", Setting("size", "Text size", minimum=6, maximum=40), Setting("zoom", "Zoom", keywords="magnify")], icon="edit"),
        Category("Appearance", [Setting("mode", "Theme", choices=[("light", "Light"), ("dark", "Dark")]), Setting("accent", "Accent", kind="colour"),
                                Setting("face", "Editor font", kind="font")]),
        Category("Keys", [Setting("save_keys", "Save", kind="shortcut"),
                          Setting("lists", "Lists", widget=lambda master: fields.CheckGroup(master, items=["Draft", "Done"]))]),
    ]


@pytest.fixture
def store(tk_root: tk.Tk, tmp_path: Path) -> settings.Settings:
    tk_root.deiconify()
    return settings.Settings(tk_root, app_name="test", keys=KEYS, folder=str(tmp_path), remember_window=False)


@pytest.fixture
def errors(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[BaseException]]:
    found: list[BaseException] = []
    monkeypatch.setattr(tk_root, "report_callback_exception", lambda _kind, error, _trace: found.append(error))
    yield found


def opened(tk_root: tk.Tk, store: settings.Settings, **options: Any) -> PreferencesDialog:
    dialog = PreferencesDialog(tk_root, store, options.pop("pages", None) or categories(), **options)
    dialog.show()
    tk_root.update()
    return dialog


def key(widget: tk.Misc, sequence: str) -> None:
    widget.focus_force()
    widget.update()
    widget.event_generate(sequence)
    widget.update()


def typed(dialog: PreferencesDialog, name: str, text: str) -> tk.Entry:
    dialog.show_setting(name)
    entry = dialog.control(name).entry
    entry.focus_force()
    entry.update()
    entry.delete(0, "end")
    entry.insert(0, text)
    entry.update()
    return entry


def leave(dialog: PreferencesDialog) -> None:
    dialog.window.search_box.entry.focus_force()
    dialog.window.update()


def test_each_kind_shows_the_stored_value(tk_root: tk.Tk, store: settings.Settings) -> None:
    dialog = opened(tk_root, store)
    for name in ("autosave", "author", "size", "zoom", "mode", "accent", "face", "save_keys", "lists"):
        dialog.show_setting(name)
    shown = {name: dialog.control(name).value for name in ("autosave", "author", "accent", "save_keys", "lists")}
    assert shown == {"autosave": True, "author": "Ada", "accent": "#2563eb", "save_keys": "Ctrl+S", "lists": ["Draft"]}
    assert (int(dialog.control("size").value), float(dialog.control("zoom").value)) == (12, 1.5)
    assert dialog.control("mode").get() == "Light" and dialog.control("face").text == "Helvetica 11"
    assert not any(dialog.error(name) for name in dialog.specs)
    assert not dialog.window.pending
    dialog.close()
    assert not dialog.is_open and not Path(store.path).exists()  # looking changes nothing


def test_instant_changes_are_stored_at_once_and_text_when_it_is_left(tk_root: tk.Tk, store: settings.Settings) -> None:
    changes: list[tuple[str, Any]] = []
    store.changed = lambda _store, name, value: changes.append((name, value))
    dialog = opened(tk_root, store)
    key(dialog.control("autosave"), "<space>")
    assert changes == [("autosave", False)]
    typed(dialog, "size", "20")
    assert store["size"] == 12
    leave(dialog)
    assert store["size"] == 20 and type(store["size"]) is int
    entry = typed(dialog, "author", "Grace")
    key(entry, "<Return>")
    assert store["author"] == "Grace" and dialog.is_open
    dialog.show_setting("mode")
    box = dialog.control("mode")
    box.current(1)
    box.event_generate("<<ComboboxSelected>>")
    assert store["mode"] == "dark"
    dialog.show_setting("accent")
    dialog.control("accent").value = "#ff0000"
    dialog.show_setting("lists")
    dialog.control("lists").value = ["Draft", "Done"]
    assert store["accent"] == "#ff0000" and store["lists"] == ["Draft", "Done"]
    dialog.show_setting("save_keys")
    key(dialog.control("save_keys").entry, "<Control-d>")
    assert store["save_keys"] == "Ctrl+D"


def test_closing_keeps_what_was_typed_in_the_instant_form(tk_root: tk.Tk, store: settings.Settings) -> None:
    dialog = opened(tk_root, store)
    typed(dialog, "author", "Linus")
    dialog.close()
    assert store["author"] == "Linus" and not dialog.is_open


def test_ok_cancel_and_apply(tk_root: tk.Tk, store: settings.Settings) -> None:
    dialog = opened(tk_root, store, instant=False)
    window = dialog.window
    assert window.apply_button.instate(["disabled"])
    key(dialog.control("autosave"), "<space>")
    typed(dialog, "author", "Grace")
    assert window.apply_button.instate(["!disabled"]) and store["autosave"] is True and store["author"] == "Ada"
    dialog.show_category("Appearance")
    dialog.show_category("Editor")
    assert dialog.control("autosave").value is False  # what waits is still shown
    window.apply_button.invoke()
    assert (store["autosave"], store["author"]) == (False, "Grace") and dialog.is_open
    assert window.apply_button.instate(["disabled"])
    key(dialog.control("autosave"), "<space>")
    dialog.cancel()
    assert store["autosave"] is False and not dialog.is_open
    dialog.show()
    tk_root.update()
    typed(dialog, "size", "33")
    key(dialog.window.search_box.entry, "<Escape>")  # an empty search box leaves the key to the window
    assert not dialog.is_open and store["size"] == 12
    dialog.show()
    tk_root.update()
    entry = typed(dialog, "size", "33")
    key(entry, "<Return>")
    assert store["size"] == 33 and not dialog.is_open


def test_a_value_back_to_what_is_stored_is_not_waiting(tk_root: tk.Tk, store: settings.Settings) -> None:
    dialog = opened(tk_root, store, instant=False)
    key(dialog.control("autosave"), "<space>")
    key(dialog.control("autosave"), "<space>")
    assert not dialog.window.pending and dialog.window.apply_button.instate(["disabled"])


@pytest.mark.parametrize(("name", "text", "message"), [
    ("size", "99", "from 6 to 40"), ("size", "", "number"), ("size", "2", "from 6 to 40"),
])
def test_a_wrong_number_is_said_at_the_row_and_not_stored(tk_root: tk.Tk, store: settings.Settings, name: str, text: str, message: str) -> None:
    dialog = opened(tk_root, store)
    typed(dialog, name, text)
    leave(dialog)
    assert message in dialog.error(name) and store[name] == 12
    typed(dialog, name, "14")
    leave(dialog)
    assert dialog.error(name) == "" and store[name] == 14


def test_ok_goes_to_the_row_that_is_refused(tk_root: tk.Tk, store: settings.Settings) -> None:
    pages = [Category("Editor", [Setting("author", "Name", check=lambda name: "" if name.strip() else "A name is needed.")]),
             Category("Other", [Setting("autosave", "Autosave")])]
    dialog = opened(tk_root, store, instant=False, pages=pages)
    typed(dialog, "author", "  ")
    dialog.show_setting("autosave")
    key(dialog.control("autosave"), "<space>")
    dialog.ok()
    assert dialog.is_open and dialog.window.current == "Editor" and dialog.error("author") == "A name is needed."
    assert store["author"] == "Ada" and store["autosave"] is True
    typed(dialog, "author", "Bo")
    dialog.ok()
    assert not dialog.is_open and (store["author"], store["autosave"]) == ("Bo", False)


def test_a_check_that_fails_is_reported_and_stores_nothing(tk_root: tk.Tk, store: settings.Settings, errors: list[BaseException]) -> None:
    def check(_value: Any) -> str:
        raise RuntimeError("broken")

    dialog = opened(tk_root, store, pages=[Category("E", [Setting("autosave", "Autosave", check=check)])])
    key(dialog.control("autosave"), "<space>")
    assert store["autosave"] is True and "could not be checked" in dialog.error("autosave")
    assert [str(error) for error in errors] == ["broken"]


def test_a_saved_value_that_no_control_can_show_is_said_and_kept(tk_root: tk.Tk, store: settings.Settings) -> None:
    store["mode"], store["accent"], store["save_keys"], store["face"] = "purple", "no colour", "Ctrl+Nothing+X", {"a": 1}
    dialog = opened(tk_root, store)
    for name in ("mode", "accent", "save_keys", "face"):
        dialog.show_setting(name)
        assert "cannot be used" in dialog.error(name), name
    dialog.close()
    assert (store["mode"], store["accent"], store["save_keys"], store["face"]) == ("purple", "no colour", "Ctrl+Nothing+X", {"a": 1})


def test_restore_defaults_of_the_shown_page_only(tk_root: tk.Tk, store: settings.Settings) -> None:
    store["autosave"], store["size"], store["mode"], store["author"] = False, 30, "dark", "Zed"
    dialog = opened(tk_root, store)
    dialog.window.restore_button.invoke()
    assert (store["autosave"], store["size"], store["author"], store["mode"]) == (True, 12, "Ada", "dark")
    assert dialog.control("size").value == 12
    dialog.restore_defaults("Appearance")
    assert store["mode"] == "light" and dialog.window.current == "Editor"
    dialog.close()


def test_restore_defaults_waits_for_ok(tk_root: tk.Tk, store: settings.Settings) -> None:
    store["size"] = 30
    dialog = opened(tk_root, store, instant=False)
    dialog.restore_defaults()
    assert store["size"] == 30 and dialog.control("size").value == 12
    dialog.ok()
    assert store["size"] == 12


def test_search_finds_titles_words_keywords_and_choices(tk_root: tk.Tk, store: settings.Settings) -> None:
    dialog = PreferencesDialog(tk_root, store, categories())
    assert dialog.search("save") == ["autosave", "save_keys"]
    assert dialog.search("MAGNIFY") == ["zoom"]
    assert dialog.search("dark theme") == ["mode"]
    assert dialog.search("moment typing") == ["autosave"]
    assert dialog.search("") == dialog.search("   ") == dialog.search("nothing like it") == []


def test_the_search_box_leads_to_the_row(tk_root: tk.Tk, store: settings.Settings) -> None:
    dialog = opened(tk_root, store)
    window = dialog.window
    window.search_box.value = "font"
    window.search_box.search()
    tk_root.update()
    assert [getattr(item, "value", item) for item in window.sidebar.items] == ["Appearance", "face"]
    key(window.search_box.entry, "<Return>")
    assert window.current == "Appearance" and window.rows["face"].targeted
    assert window.focus_get() is dialog.control("face")
    window.search_box.value = "zoom"
    window.search_box.search()
    key(window.search_box.entry, "<Down>")
    assert window.focus_get() is window.sidebar.list
    key(window.sidebar.list, "<Down>")
    key(window.sidebar.list, "<Return>")
    assert window.current == "Editor" and window.rows["zoom"].targeted
    window.search_box.value = "zzz"
    window.search_box.search()
    assert window.sidebar.items == ["Nothing found"]
    key(window.search_box.entry, "<Escape>")
    tk_root.update()
    assert dialog.is_open and [item.value for item in window.sidebar.items] == ["Editor", "Appearance", "Keys"] and window.sidebar.value == "Editor"
    key(window.search_box.entry, "<Escape>")
    assert not dialog.is_open


def test_a_row_far_down_is_scrolled_into_view(tk_root: tk.Tk, tmp_path: Path) -> None:
    keys = [{"name": f"k{n}", "type": "bool"} for n in range(60)]
    many = settings.Settings(tk_root, app_name="many", keys=keys, folder=str(tmp_path), remember_window=False)
    tk_root.deiconify()
    dialog = opened(tk_root, many, pages=[Category("All", [Setting(f"k{n}", f"Number {n}") for n in range(60)])])
    dialog.show(setting="k59")
    tk_root.update()
    view = dialog.window.scroller.canvas
    control = dialog.control("k59")
    assert view.winfo_rooty() <= control.winfo_rooty() <= view.winfo_rooty() + view.winfo_height()


def test_the_font_button_opens_the_dialog(tk_root: tk.Tk, store: settings.Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []

    def execute(self: choosers.FontDialog) -> tuple[Any, ...]:
        seen.append(self.initialfont)
        return ("Courier", 14, "bold")

    monkeypatch.setattr(choosers.FontDialog, "execute", execute)
    dialog = opened(tk_root, store)
    dialog.show_setting("face")
    dialog.control("face").invoke()
    assert seen == [("Helvetica", 11)] and store["face"] == ["Courier", 14, "bold"]
    assert dialog.control("face").text == "Courier 14 bold"
    monkeypatch.setattr(choosers.FontDialog, "execute", lambda _self: None)
    dialog.control("face").invoke()
    assert store["face"] == ["Courier", 14, "bold"]


def test_execute_says_whether_something_was_stored(tk_root: tk.Tk, store: settings.Settings) -> None:
    dialog = PreferencesDialog(tk_root, store, categories(), instant=False)

    def change_and_ok() -> None:
        key(dialog.control("autosave"), "<space>")
        dialog.ok()

    tk_root.after(300, change_and_ok)
    assert dialog.execute() is True
    tk_root.after(300, dialog.cancel)
    assert dialog.execute() is False
    instant = PreferencesDialog(tk_root, store, categories())
    tk_root.after(300, instant.close)
    assert instant.execute() is False


@pytest.mark.parametrize(("pages", "message"), [
    ([], "one or more"),
    ([Category("A", [Setting("nope", "N")])], "no key"),
    ([Category("A", [Setting("size", "S", kind="switch")])], "needs a key of type bool"),
    ([Category("A", [Setting("lists", "L")])], "give it a kind"),
    ([Category("A", [Setting("mode", "M", kind="choice")])], "no choices"),
    ([Category("A", [Setting("size", "S", choices=["small"])])], "must be int"),
    ([Category("A", [Setting("mode", "M", choices=[("a", "x"), ("b", "x")])])], "different words"),
    ([Category("A", [Setting("size", "S"), Setting("size", "T")])], "twice"),
    ([Category("A"), Category("A")], "different titles"),
    ([Category("A", icon="nothing")], "icon"),
])
def test_wrong_descriptions_are_refused(tk_root: tk.Tk, store: settings.Settings, pages: list[Category], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        PreferencesDialog(tk_root, store, pages)


def test_wrong_arguments(tk_root: tk.Tk, store: settings.Settings) -> None:
    for wrong in (lambda: Setting("", "T"), lambda: Setting("a", " "), lambda: Setting("a", "A", kind="dial"), lambda: Setting("a", "A", choices="ab"),
                  lambda: Setting("a", "A", decimals=40), lambda: Category(""), lambda: Category("A", [1]), lambda: PreferencesDialog(tk_root, {}, categories())):
        with pytest.raises(ValueError):
            wrong()
    dialog = PreferencesDialog(tk_root, store, categories())
    with pytest.raises(ValueError):
        dialog.show("nope")
    with pytest.raises(RuntimeError):
        dialog.control("size")
    bad = PreferencesDialog(tk_root, store, [Category("A", [Setting("lists", "L", widget=lambda master: tk.Label(master))])])
    with pytest.raises(ValueError, match="watch"):
        bad.show()


@pytest.mark.parametrize(("style", "mode", "contrast"), [("modern", "light", ""), ("modern", "dark", ""), ("win95", "light", ""), ("beos", "light", ""), ("modern", "light", "high")])
def test_styles_and_a_change_of_theme(tk_root: tk.Tk, store: settings.Settings, errors: list[BaseException], style: str, mode: str, contrast: str) -> None:
    theme.attach(tk_root, {"style": style, "mode": mode, **({"contrast": contrast} if contrast else {})})
    dialog = opened(tk_root, store)
    typed(dialog, "size", "99")
    leave(dialog)
    row = dialog.window.rows["size"]
    assert str(row.error.cget("foreground")) == look.colours(dialog.window)["danger"]
    theme.get(tk_root).set_mode("dark" if mode == "light" else "light")
    tk_root.update()
    assert str(row.error.cget("foreground")) == look.colours(dialog.window)["danger"]
    dialog.close()
    tk_root.update()
    assert errors == []


def test_a_closed_dialog_is_freed(tk_root: tk.Tk, store: settings.Settings, errors: list[BaseException]) -> None:
    theme.attach(tk_root, {})
    dialog = opened(tk_root, store)
    for name in dialog.specs:
        dialog.show_setting(name)
    window = weakref.ref(dialog.window)
    control = weakref.ref(dialog.control("autosave"))
    dialog.close()
    dialog.window = None
    for _ in range(5):
        tk_root.update()
        tk_root.after(50)
    gc.collect()
    assert window() is None and control() is None and errors == []


def test_a_custom_control_cannot_change_the_stored_list_or_the_default(tk_root: tk.Tk, store: settings.Settings) -> None:
    class Adder(tk.Label):
        value: list[str] = []

        def watch(self, callback: Any) -> None:
            self.callback = callback

    dialog = opened(tk_root, store, instant=False, pages=[Category("A", [Setting("lists", "Lists", widget=Adder)])])
    dialog.control("lists").value.append("Done")
    assert store["lists"] == ["Draft"] and store.keys["lists"][1] == ["Draft"]
    dialog.cancel()


def test_typing_and_cancelling_stores_nothing_and_raises_nothing(tk_root: tk.Tk, store: settings.Settings, errors: list[BaseException]) -> None:
    dialog = opened(tk_root, store, instant=False)
    typed(dialog, "size", "99")
    dialog.cancel()
    tk_root.update()
    assert store["size"] == 12 and errors == []


def test_the_file_holds_the_values(tk_root: tk.Tk, store: settings.Settings) -> None:
    dialog = opened(tk_root, store)
    key(dialog.control("autosave"), "<space>")
    dialog.close()
    store.save()
    assert json.loads(Path(store.path).read_text(encoding="utf-8"))["autosave"] is False


@pytest.mark.parametrize(("label", "stored"), [("Cancel", True), ("Apply", False), ("OK", False), ("Restore defaults", True)])
def test_enter_on_a_button_presses_that_button(tk_root: tk.Tk, tmp_path: Any, label: str, stored: bool) -> None:
    """Enter on Cancel must not be taken for OK and store what was to be discarded."""
    store = settings.Settings(tk_root, app_name="t", folder=str(tmp_path), remember_window=False,
                              keys=[{"name": "auto", "type": "bool", "default": True}])
    dialog = PreferencesDialog(tk_root, store, [Category("A", [Setting("auto", "Auto")])], instant=False)
    dialog.show()
    tk_root.update()
    dialog.control("auto").value = False
    tk_root.update()

    def buttons(widget: tk.Misc) -> list[tk.Misc]:
        return [found for child in widget.winfo_children() for found in ([child] if child.winfo_class() == "TButton" else buttons(child))]

    button = next(button for button in buttons(dialog.window) if str(button.cget("text")) == label)
    key(button, "<Return>")
    assert store["auto"] is stored
    assert dialog.is_open is (label in ("Apply", "Restore defaults"))
    if label == "Restore defaults":
        assert dialog.control("auto").value is True
    dialog.close()
