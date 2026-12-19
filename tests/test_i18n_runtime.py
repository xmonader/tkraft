"""Translator: catalogs, relabelling open windows, plurals, and mirrored layouts."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import ttk

import pytest

from tkraft import i18n

DE = '''msgid ""
msgstr ""
"Content-Type: text/plain; charset=UTF-8\\n"
"Plural-Forms: nplurals=2; plural=(n != 1);\\n"

msgid "Save"
msgstr "Speichern"

msgid "File"
msgstr "Datei"

#, fuzzy
msgid "Open"
msgstr "Oeffnen (nicht geprueft)"

msgctxt "verb"
msgid "Close"
msgstr "Schliessen"

msgctxt "adjective"
msgid "Close"
msgstr "Nah"

msgid "%d file"
msgid_plural "%d files"
msgstr[0] "%d Datei"
msgstr[1] "%d Dateien"

msgid "Line one\\nLine two"
msgstr "Zeile eins\\nZeile zwei"

msgid "Quote \\"x\\" and backslash \\\\"
msgstr "Zitat \\"x\\" und Backslash \\\\"
'''
AR = 'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=UTF-8\\n"\n\nmsgid "Save"\nmsgstr "\u062d\u0641\u0638"\n'


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    place = tmp_path / "locale"
    place.mkdir()
    (place / "de.po").write_text(DE, encoding="utf-8")
    (place / "ar.po").write_text(AR, encoding="utf-8")
    return place


def make(root: tk.Tk, folder: Path, **options) -> i18n.Translator:
    root.deiconify()
    return i18n.Translator(root, folder=str(folder), **options)


# -- the catalog -------------------------------------------------------------------------------------------


def test_a_po_file_is_read_with_context_plural_escapes_and_without_fuzzy_entries(tk_root: tk.Tk, folder: Path) -> None:
    translator = make(tk_root, folder)
    assert translator.set_language("de") == "de"
    assert translator.tr("Save") == "Speichern"
    assert translator.tr("Close", "verb") == "Schliessen" and translator.tr("Close", "adjective") == "Nah"
    assert translator.tr("Open") == "Open", "a fuzzy entry is not used"
    assert translator.tr("Line one\nLine two") == "Zeile eins\nZeile zwei"
    assert translator.tr('Quote "x" and backslash \\') == 'Zitat "x" und Backslash \\'
    assert translator.tr("never translated") == "never translated" and translator.tr("") == ""
    assert translator.trn("%d file", "%d files", 1) % 1 == "1 Datei" and translator.trn("%d file", "%d files", 3) % 3 == "3 Dateien"
    assert translator.trn("%d cat", "%d cats", 2) % 2 == "2 cats"


def test_a_compiled_mo_gives_the_same_answers(tk_root: tk.Tk, folder: Path) -> None:
    entries = i18n.parse_po(DE)
    (folder / "de.po").unlink()
    (folder / "de.mo").write_bytes(i18n.compile_mo(entries))
    translator = make(tk_root, folder)
    translator.set_language("de")
    assert translator.tr("Save") == "Speichern" and translator.trn("%d file", "%d files", 2) % 2 == "2 Dateien"


def test_the_classic_folder_layout_is_found(tk_root: tk.Tk, tmp_path: Path) -> None:
    place = tmp_path / "loc" / "fr" / "LC_MESSAGES"
    place.mkdir(parents=True)
    (place / "notes.mo").write_bytes(i18n.compile_mo(i18n.parse_po('msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=UTF-8\\n"\n\nmsgid "Save"\nmsgstr "Enregistrer"\n')))
    translator = i18n.Translator(tk_root, folder=str(tmp_path / "loc"), domain="notes")
    assert translator.available() == ["fr"] and translator.set_language("fr") == "fr" and translator.tr("Save") == "Enregistrer"


def test_po_text_survives_write_and_read(tk_root: tk.Tk) -> None:
    entries = i18n.parse_po(DE)
    again = i18n.parse_po(i18n.write_po(entries))
    assert [(e["msgctxt"], e["msgid"], e["msgid_plural"], e["msgstr"], e["flags"]) for e in again] == \
           [(e["msgctxt"], e["msgid"], e["msgid_plural"], e["msgstr"], e["flags"]) for e in entries]


@pytest.mark.parametrize(
    "content",
    ["", "garbage", 'msgid "x"\nmsgstr', 'msgid "x\nmsgstr "y"', 'msgstr "orphan"', '"floating"', 'msgid "a"\nmsgstr[999] "b"', "\x00\x01\x02", 'msgid "a\\"\nmsgstr "b"'],
)
def test_a_damaged_catalog_is_skipped_with_a_message_and_the_original_text_shows(tk_root: tk.Tk, folder: Path, content: str, capsys) -> None:
    (folder / "de.po").write_text(content, encoding="utf-8")
    translator = make(tk_root, folder)
    translator.set_language("de")
    assert translator.tr("Save") == "Save"
    if content.strip():
        assert translator.problems, "a catalog that cannot be read is listed in problems"


def test_a_binary_file_that_is_not_a_catalog_and_one_that_is_too_large_are_skipped(tk_root: tk.Tk, folder: Path) -> None:
    (folder / "de.po").unlink()
    (folder / "de.mo").write_bytes(b"\x00" * 100)
    translator = make(tk_root, folder)
    translator.set_language("de")
    assert translator.tr("Save") == "Save" and translator.problems and "de.mo" in translator.problems[0]


@pytest.mark.parametrize("code", ["../etc/passwd", "de/../../x", "d", "de;rm", "de\x00", "/abs", "de_DE_X_Y_Z", " de"])
def test_a_language_code_can_never_name_a_path(tk_root: tk.Tk, folder: Path, code: str) -> None:
    translator = make(tk_root, folder)
    with pytest.raises(ValueError):
        translator.set_language(code)
    with pytest.raises(ValueError):
        make(tk_root, folder, language=code)


def test_a_catalog_that_is_a_link_out_of_the_folder_is_not_read(tk_root: tk.Tk, folder: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside.po"
    outside.write_text('msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=UTF-8\\n"\n\nmsgid "Save"\nmsgstr "STOLEN"\n')
    (folder / "xx.po").symlink_to(outside)
    translator = make(tk_root, folder)
    translator.set_language("xx")
    assert translator.tr("Save") == "Save" and "xx" not in translator.available()


def test_the_system_language_is_used_when_none_is_given(tk_root: tk.Tk, folder: Path, monkeypatch) -> None:
    for name in ("LANGUAGE", "LC_ALL", "LC_MESSAGES"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LANG", "de_DE.UTF-8")
    translator = make(tk_root, folder)
    assert translator.start() == "de" and translator.tr("Save") == "Speichern"
    monkeypatch.setenv("LANG", "xx_YY.UTF-8")
    assert make(tk_root, folder).start() == ""
    assert i18n.system_languages()[:2] == ["xx_YY", "xx"]


# -- relabelling -------------------------------------------------------------------------------------------


def build_window(root: tk.Tk):
    root.title("Save")
    label = tk.Label(root, text="Save")
    label.pack()
    button = ttk.Button(root, text="File")
    button.pack()
    frame = tk.LabelFrame(root, text="File")
    frame.pack()
    notebook = ttk.Notebook(root)
    page = ttk.Frame(notebook)
    notebook.add(page, text="Save")
    notebook.pack()
    tree = ttk.Treeview(root, columns=("a",))
    tree.heading("#0", text="File")
    tree.heading("a", text="Save")
    tree.pack()
    bar = tk.Menu(root, tearoff=False)
    sub = tk.Menu(bar, tearoff=False)
    sub.add_command(label="Save", underline=0)
    sub.add_separator()
    sub.add_command(label="File")
    bar.add_cascade(label="File", menu=sub, underline=0)
    root.configure(menu=bar)
    entry = tk.Entry(root)
    entry.insert(0, "Save")
    entry.pack()
    return label, button, frame, notebook, page, tree, sub, bar, entry


def test_switching_languages_relabels_every_kind_of_text_and_back(tk_root: tk.Tk, folder: Path) -> None:
    label, button, frame, notebook, page, tree, sub, bar, entry = build_window(tk_root)
    translator = make(tk_root, folder)
    seen = []
    translator.language_changed = lambda t, code: seen.append(code)
    translator.set_language("de")
    assert label.cget("text") == "Speichern" and str(button.cget("text")) == "Datei" and frame.cget("text") == "Datei"
    assert tk_root.title() == "Speichern" and notebook.tab(page, "text") == "Speichern"
    assert tree.heading("#0", "text") == "Datei" and tree.heading("a", "text") == "Speichern"
    assert sub.entrycget(0, "label") == "Speichern" and sub.entrycget(2, "label") == "Datei" and bar.entrycget(0, "label") == "Datei"
    assert entry.get() == "Save", "the content of an entry is never translated"
    translator.set_language("en")
    assert label.cget("text") == "Save" and tk_root.title() == "Save" and sub.entrycget(0, "label") == "Save"
    translator.set_language("de")
    translator.set_language("ar")
    assert label.cget("text") == "\u062d\u0641\u0638" and str(button.cget("text")) == "File", "a text the language lacks stays original"
    assert seen == ["de", "en", "de", "ar"]


def test_text_the_program_set_itself_is_left_alone_until_the_next_switch(tk_root: tk.Tk, folder: Path) -> None:
    label = tk.Label(tk_root, text="Save")
    label.pack()
    translator = make(tk_root, folder)
    translator.set_language("de")
    label.configure(text="Count: 5")
    translator.apply()
    assert label.cget("text") == "Count: 5", "changed by code: not put back to the original"
    label.configure(text="File")
    translator.set_language("de")
    assert label.cget("text") == "Datei"
    translator.set_language("en")
    assert label.cget("text") == "File"


def test_a_menu_mnemonic_is_dropped_when_the_new_text_is_too_short(tk_root: tk.Tk, folder: Path, tmp_path: Path) -> None:
    (folder / "de.po").write_text('msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=UTF-8\\n"\n\nmsgid "Long caption"\nmsgstr "X"\n', encoding="utf-8")
    bar = tk.Menu(tk_root, tearoff=False)
    bar.add_command(label="Long caption", underline=8)
    tk_root.configure(menu=bar)
    translator = make(tk_root, folder)
    translator.set_language("de")
    assert bar.entrycget(0, "label") == "X" and int(bar.entrycget(0, "underline")) == -1


def test_tooltips_follow_the_language(tk_root: tk.Tk, folder: Path) -> None:
    from tkraft.tooltip import Tooltip

    button = ttk.Button(tk_root, text="x")
    button.pack()
    tip = Tooltip(button, "Save")
    make(tk_root, folder).set_language("de")
    assert tip.text() == "Speichern"


def test_widgets_destroyed_between_switches_do_not_break_the_next_one(tk_root: tk.Tk, folder: Path) -> None:
    gone = tk.Label(tk_root, text="Save")
    gone.pack()
    translator = make(tk_root, folder)
    translator.set_language("de")
    gone.destroy()
    translator.set_language("en")


# -- direction ---------------------------------------------------------------------------------------------


def test_arabic_mirrors_place_pack_and_grid_and_going_back_restores_everything(tk_root: tk.Tk, folder: Path) -> None:
    tk_root.geometry("400x300")
    tk_root.deiconify()
    placed = tk.Frame(tk_root, width=400, height=60)
    placed.pack(fill="x")
    a = tk.Label(placed, text="Save", anchor="w", justify="left")
    a.place(x=10, y=5, width=100, height=20)
    b = tk.Label(placed, text="b")
    b.place(relx=0.5, x=4, y=30, relwidth=0.25, height=20)
    packed = tk.Frame(tk_root, width=400, height=30)
    packed.pack(fill="x")
    left = tk.Label(packed, text="L")
    left.pack(side="left", padx=(2, 20))
    right = tk.Label(packed, text="R")
    right.pack(side="right")
    gridded = tk.Frame(tk_root)
    gridded.pack(fill="x")
    c0 = tk.Label(gridded, text="c0")
    c0.grid(row=0, column=0, sticky="w")
    c1 = tk.Label(gridded, text="c1")
    c1.grid(row=0, column=1, sticky="ew")
    c2 = tk.Label(gridded, text="c2")
    c2.grid(row=0, column=2, columnspan=1)
    gridded.grid_columnconfigure(1, weight=3)
    tk_root.update()
    before = {w: (w.winfo_x(), w.winfo_y(), w.winfo_width()) for w in (a, b, left, right, c0, c1, c2)}

    translator = make(tk_root, folder)
    translator.set_language("ar")
    tk_root.update()
    assert translator.is_rtl
    assert a.winfo_x() == 400 - before[a][0] - before[a][2] and a.winfo_width() == before[a][2]
    assert b.winfo_x() + b.winfo_width() == 400 - before[b][0], "a widget placed by fractions is mirrored too"
    assert str(left.pack_info()["side"]) == "right" and str(right.pack_info()["side"]) == "left"
    assert [int(w.grid_info()["column"]) for w in (c0, c1, c2)] == [2, 1, 0]
    assert str(c0.grid_info()["sticky"]) == "e" and str(c1.grid_info()["sticky"]) == "ew"
    assert str(a.cget("anchor")) == "e" and str(a.cget("justify")) == "right"
    assert gridded.grid_columnconfigure(1, "weight") == 3

    translator.set_language("de")
    tk_root.update()
    assert not translator.is_rtl
    assert {w: (w.winfo_x(), w.winfo_y(), w.winfo_width()) for w in (a, b, left, right, c0, c1, c2)} == before
    assert str(a.cget("anchor")) == "w" and str(a.cget("justify")) == "left"
    assert [int(w.grid_info()["column"]) for w in (c0, c1, c2)] == [0, 1, 2]
    assert left.pack_info()["padx"] in ((2, 20), "2 20", ("2", "20")) or tuple(map(int, left.pack_info()["padx"])) == (2, 20)


def test_mirroring_follows_a_resize_of_the_window(tk_root: tk.Tk, folder: Path) -> None:
    tk_root.geometry("400x200")
    tk_root.deiconify()
    box = tk.Label(tk_root, text="x")
    box.place(x=10, y=10, width=50, height=20)
    tk_root.update()
    make(tk_root, folder).set_language("ar")
    tk_root.update()
    assert box.winfo_x() == 400 - 10 - 50
    tk_root.geometry("600x200")
    tk_root.update()
    assert box.winfo_x() == 600 - 10 - 50, "a mirrored widget stays at the right edge when the window grows"


def test_a_widget_placed_by_another_anchor_is_left_and_reported(tk_root: tk.Tk, folder: Path) -> None:
    tk_root.geometry("400x200")
    tk_root.deiconify()
    box = tk.Label(tk_root, text="x")
    box.place(x=100, y=10, anchor="n")
    tk_root.update()
    translator = make(tk_root, folder)
    translator.set_language("ar")
    assert str(box) in translator.rtl_skipped and box.winfo_manager() == "place"


def test_rtl_on_and_off_override_the_language_and_a_bad_mode_is_refused(tk_root: tk.Tk, folder: Path) -> None:
    label = tk.Label(tk_root, text="x", justify="left")
    label.pack()
    on = make(tk_root, folder, rtl="on")
    on.set_language("de")
    assert on.is_rtl and str(label.cget("justify")) == "right"
    on.rtl = "off"
    on.set_language("de")
    assert not on.is_rtl and str(label.cget("justify")) == "left"
    off = make(tk_root, folder, rtl="off")
    off.set_language("ar")
    assert not off.is_rtl
    with pytest.raises(ValueError):
        make(tk_root, folder, rtl="sideways")


def test_which_languages_are_right_to_left() -> None:
    assert all(i18n.is_rtl(code) for code in ("ar", "he", "fa", "ur", "ar_EG", "he-IL"))
    assert not any(i18n.is_rtl(code) for code in ("", "en", "de", "ja", "arx"))
