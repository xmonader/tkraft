"""The Save, About and Page setup dialogs, driven through real windows."""

from __future__ import annotations

import dataclasses
import os
import tkinter as tk
import webbrowser
from collections.abc import Callable
from pathlib import Path
from tkinter import ttk
from typing import Any

import pytest

from driving import widgets
from tkraft import buttons, look, pdf, press, print_layout, sysdialogs, theme

STYLES = ("win95", "beos")
TYPES = (("Text", "*.txt"), ("Markdown", "*.md *.markdown"), ("All files", "*.*"))


def windows(parent: tk.Misc) -> list[Any]:
    return [child for child in parent.winfo_children() if isinstance(child, tk.Toplevel)]


def run(root: tk.Tk, dialog: Any, script: Callable[[Any], None]) -> Any:
    """Open ``dialog``, run ``script(window)`` once it is up and return what ``execute()`` returned."""
    errors: list[BaseException] = []
    ran: list[bool] = []

    def close_all() -> None:
        for window in windows(root):
            window.destroy()

    def play() -> None:
        ran.append(True)
        try:
            script(windows(root)[0])
        except BaseException as error:  # noqa: BLE001  # raised again below: Tk would only print it
            errors.append(error)
            close_all()

    root.deiconify()
    root.update()
    root.after(80, play)
    guard = root.after(6000, lambda: (errors.append(AssertionError("the dialog was left open")), close_all()))
    result = dialog.execute()
    root.after_cancel(guard)
    if errors:
        raise errors[0]
    assert ran, "no window stayed open"
    assert root.grab_current() is None
    assert not windows(root)
    return result


def later(window: tk.Misc, answer: Callable[[Any], None]) -> list[Any]:
    """Deal with the dialog that the next action opens over ``window``."""
    seen: list[Any] = []

    def play() -> None:
        over = windows(window)
        if not over:
            window.after(30, play)
            return
        seen.append(over[0])
        answer(over[0])

    window.after(60, play)
    return seen


def button(window: tk.Misc, text: str) -> press.Button:
    return next(w for w in widgets(window) if isinstance(w, press.Button) and w.text == text)


def texts(window: tk.Misc) -> list[str]:
    return [str(w.cget("text")) for w in widgets(window) if isinstance(w, ttk.Label)]


def key(widget: Any, sequence: str) -> None:
    target = getattr(widget, "entry", widget)
    target.focus_force()
    target.update()
    target.event_generate(sequence)


def middle(rows: Any, row: int) -> int:
    _x, top, _wide, high = rows.row_box(row)
    return top + high // 2


def double(rows: Any, row: int) -> None:
    y = middle(rows, row)
    for _ in range(2):
        rows.event_generate("<ButtonPress-1>", x=10, y=y)
        rows.event_generate("<ButtonRelease-1>", x=10, y=y)


def click(rows: Any, row: int) -> None:
    y = middle(rows, row)
    rows.event_generate("<ButtonPress-1>", x=10, y=y, time=90000)
    rows.event_generate("<ButtonRelease-1>", x=10, y=y, time=90000)


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "Zoo").mkdir()
    (tmp_path / "apps").mkdir()
    (tmp_path / "apps" / "inner.txt").write_text("i")
    (tmp_path / "b.txt").write_text("b")
    (tmp_path / "a.md").write_text("a")
    (tmp_path / ".secret.txt").write_text("s")
    return tmp_path


def saver(root: tk.Tk, folder: Path, **options: Any) -> sysdialogs.SaveDialog:
    return sysdialogs.SaveDialog(root, filetypes=TYPES, initialdir=folder, **options)


# -- SaveDialog: browsing ------------------------------------------------------------------------


def test_the_list_has_folders_first_then_files_of_the_type(tk_root: tk.Tk, folder: Path) -> None:
    def script(w: Any) -> None:
        assert w.file_list.rows == ["apps/", "Zoo/", "b.txt"]
        assert str(folder) in w.location.cget("text")
        w.kind.current(1)
        w.kind.event_generate("<<ComboboxSelected>>")
        assert w.file_list.rows == ["apps/", "Zoo/", "a.md"]
        w.kind.current(2)
        w.kind.event_generate("<<ComboboxSelected>>")
        assert w.file_list.rows == ["apps/", "Zoo/", "a.md", "b.txt"]
        w.hidden.toggle()
        assert ".secret.txt" in w.file_list.rows
        button(w, "Cancel").invoke()

    assert run(tk_root, saver(tk_root, folder), script) is None


def test_the_mouse_enters_a_folder_picks_a_file_and_goes_up(tk_root: tk.Tk, folder: Path) -> None:
    def script(w: Any) -> None:
        w.update()
        double(w.file_list, 0)
        assert w.folder == folder / "apps" and w.file_list.rows == ["inner.txt"]
        click(w.file_list, 0)
        assert w.name_field.value == "inner.txt"
        w.up.invoke()
        assert w.folder == folder
        button(w, "Cancel").invoke()

    run(tk_root, saver(tk_root, folder), script)


def test_the_keyboard_enters_folders_goes_up_and_picks_a_file(tk_root: tk.Tk, folder: Path) -> None:
    def script(w: Any) -> None:
        key(w.file_list, "<Down>")
        key(w.file_list, "<Return>")
        assert w.folder == folder / "apps"
        key(w.file_list, "<BackSpace>")
        assert w.folder == folder
        key(w.file_list, "<End>")
        assert w.name_field.value == "b.txt"
        w.name_field.value = "new"
        key(w.name_field, "<Return>")

    assert run(tk_root, saver(tk_root, folder), script) == folder / "new.txt"


def test_a_folder_typed_in_the_name_field_is_opened(tk_root: tk.Tk, folder: Path) -> None:
    def script(w: Any) -> None:
        w.name_field.value = "apps"
        button(w, "Save").invoke()
        assert w.folder == folder / "apps" and w.name_field.value == ""
        w.name_field.value = ".."
        button(w, "Save").invoke()
        assert w.folder == folder
        w.name_field.value = str(folder / "Zoo")
        button(w, "Save").invoke()
        assert w.folder == folder / "Zoo"
        button(w, "Cancel").invoke()

    run(tk_root, saver(tk_root, folder), script)


# -- SaveDialog: the name ------------------------------------------------------------------------


def test_save_is_disabled_without_a_name_and_escape_returns_none(tk_root: tk.Tk, folder: Path) -> None:
    def script(w: Any) -> None:
        assert not button(w, "Save").enabled
        w.name_field.value = "x"
        assert button(w, "Save").enabled
        w.name_field.value = ""
        assert not button(w, "Save").enabled
        w.name_field.value = "x"
        key(w.name_field, "<Escape>")

    assert run(tk_root, saver(tk_root, folder), script) is None
    assert not (folder / "x.txt").exists()


@pytest.mark.parametrize(("index", "typed", "made"), [
    (0, "report", "report.txt"), (0, "  report  ", "report.txt"), (0, "report.csv", "report.csv"),
    (1, "report", "report.md"), (2, "report", "report"),
])
def test_the_default_extension_is_added_only_when_none_is_typed(tk_root: tk.Tk, folder: Path, index: int, typed: str, made: str) -> None:
    def script(w: Any) -> None:
        w.kind.current(index)
        w.kind.event_generate("<<ComboboxSelected>>")
        w.name_field.value = typed
        button(w, "Save").invoke()

    assert run(tk_root, saver(tk_root, folder), script) == folder / made
    assert not (folder / made).exists(), "the dialog gives a path, the program writes the file"


@pytest.mark.parametrize(("typed", "words"), [
    ("a/b", "cannot contain"), ("x" * 300, "too long"), ("x" * 253, "too long"), ("bad\tname", "control"), ("   ", "Enter a file name"),
])
def test_a_name_the_disk_cannot_hold_is_refused_in_the_dialog(tk_root: tk.Tk, folder: Path, typed: str, words: str) -> None:
    def script(w: Any) -> None:
        w.name_field.value = typed
        w.accept()
        assert words in w.message.cget("text")
        w.name_field.value = "good"
        assert w.message.cget("text").strip() == ""
        button(w, "Cancel").invoke()

    assert run(tk_root, saver(tk_root, folder), script) is None


@pytest.mark.parametrize("name", ["a<b", "con", "LPT1.txt", "dot.", "q?"])
def test_the_names_windows_refuses(name: str, tmp_path: Path) -> None:
    assert sysdialogs.name_problem(name, tmp_path, windows=True)
    assert not sysdialogs.name_problem(name, tmp_path, windows=False)


def test_a_folder_that_cannot_be_written_is_refused(tk_root: tk.Tk, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real = os.access
    monkeypatch.setattr(os, "access", lambda path, mode: False if Path(path) == folder else real(path, mode))

    def script(w: Any) -> None:
        w.name_field.value = "x"
        button(w, "Save").invoke()
        assert "not writable" in w.message.cget("text")
        button(w, "Cancel").invoke()

    assert run(tk_root, saver(tk_root, folder), script) is None


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root writes anywhere")
def test_a_real_read_only_folder_is_refused_and_has_no_new_folder(tk_root: tk.Tk, folder: Path) -> None:
    locked = folder / "Zoo"
    locked.chmod(0o500)
    try:
        def script(w: Any) -> None:
            assert not w.new_folder.enabled
            w.name_field.value = "x"
            button(w, "Save").invoke()
            assert "not writable" in w.message.cget("text")
            button(w, "Cancel").invoke()

        run(tk_root, saver(tk_root, locked), script)
    finally:
        locked.chmod(0o700)


@pytest.mark.parametrize("answer", ["Replace", "Cancel"])
def test_it_asks_before_replacing_a_file(tk_root: tk.Tk, folder: Path, answer: str) -> None:
    asked: list[Any] = []

    def script(w: Any) -> None:
        w.name_field.value = "b"

        def reply(over: Any) -> None:
            asked.extend(texts(over))
            next(x for x in widgets(over) if isinstance(x, ttk.Button) and x.cget("text") == answer).invoke()

        later(w, reply)
        button(w, "Save").invoke()
        if answer == "Cancel":
            assert w.winfo_exists() and w.grab_current() is w
            button(w, "Cancel").invoke()

    result = run(tk_root, saver(tk_root, folder), script)
    assert result == (folder / "b.txt" if answer == "Replace" else None)
    assert any("b.txt" in text for text in asked)
    assert (folder / "b.txt").read_text() == "b"


def test_a_new_folder_is_made_and_opened_and_a_taken_name_is_told(tk_root: tk.Tk, folder: Path) -> None:
    def typing(name: str) -> Callable[[Any], None]:
        def reply(over: Any) -> None:
            next(x for x in widgets(over) if isinstance(x, ttk.Entry)).insert(0, name)
            next(x for x in widgets(over) if isinstance(x, ttk.Button) and x.cget("text") == "OK").invoke()

        return reply

    def script(w: Any) -> None:
        later(w, typing("apps"))
        w.new_folder.invoke()
        assert "already exists" in w.message.cget("text") and w.folder == folder
        later(w, typing("a/b"))
        w.new_folder.invoke()
        assert "cannot contain" in w.message.cget("text")
        later(w, typing("made"))
        w.new_folder.invoke()
        assert w.folder == folder / "made" and (folder / "made").is_dir()
        button(w, "Cancel").invoke()

    run(tk_root, saver(tk_root, folder), script)


def test_nothing_is_remembered_between_runs(tk_root: tk.Tk, folder: Path) -> None:
    dialog = saver(tk_root, folder, initialfile="draft")

    def first(w: Any) -> None:
        w.name_field.value = "apps"
        button(w, "Save").invoke()
        w.name_field.value = "other"
        button(w, "Cancel").invoke()

    def second(w: Any) -> None:
        assert w.folder == folder and w.name_field.value == "draft"
        button(w, "Cancel").invoke()

    run(tk_root, dialog, first)
    run(tk_root, dialog, second)


@pytest.mark.parametrize(("options", "kind", "words"), [
    ({"filetypes": ()}, ValueError, "filetypes"), ({"filetypes": ("nonsense",)}, ValueError, "Label"),
    ({"filetypes": (("Text", ""),)}, ValueError, "filetypes"), ({"initialdir": "/no/such/folder/here"}, ValueError, "initialdir"),
    ({"initialfile": 3}, TypeError, "initialfile"), ({"initialdir": 3}, TypeError, "initialdir"),
])
def test_bad_save_arguments(tk_root: tk.Tk, options: dict, kind: type, words: str) -> None:
    with pytest.raises(kind, match=words):
        sysdialogs.SaveDialog(tk_root, **options)


# -- AboutDialog ---------------------------------------------------------------------------------


def about(root: tk.Tk, **options: Any) -> sysdialogs.AboutDialog:
    values = {"version": "2.1", "description": "Draws invoices.", "copyright": "Copyright 2026 Nile Works",
              "website": "https://nile.works/", "credits": ["Mona, design", "Omar, code"], "licence": "MIT Licence\n" + "line\n" * 80}
    return sysdialogs.AboutDialog(root, "Ledger", **{**values, **options})


def test_about_shows_the_facts_on_pages_and_opens_the_link_only_on_click(tk_root: tk.Tk) -> None:
    opened: list[str] = []

    def script(w: Any) -> None:
        shown = texts(w)
        for wanted in ("Ledger", "Version 2.1", "Draws invoices.", "Copyright 2026 Nile Works"):
            assert wanted in shown
        assert [w.book.tab(page, "text") for page in w.book.tabs()] == ["About", "Credits", "Licence"]
        assert w.pages["Credits"].get("1.0", "end-1c") == "Mona, design\nOmar, code"
        assert w.pages["Licence"].get("1.0", "end-1c").startswith("MIT Licence")
        assert str(w.pages["Licence"].cget("state")) == "disabled"
        assert opened == []
        link = next(x for x in widgets(w) if isinstance(x, buttons.LinkLabel))
        link.update()
        link.event_generate("<ButtonRelease-1>", x=5, y=5)
        assert opened == ["https://nile.works/"]
        key(link, "<Return>")
        assert len(opened) == 2 and w.winfo_exists(), "Enter on the link follows it and does not close"
        button(w, "Close").invoke()

    assert run(tk_root, about(tk_root, opener=opened.append), script) is None


def test_about_uses_webbrowser_and_says_when_it_fails(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url) or False)

    def script(w: Any) -> None:
        next(x for x in widgets(w) if isinstance(x, buttons.LinkLabel)).activate()
        assert opened == ["https://nile.works/"] and "could not be opened" in w.message.cget("text")
        key(w, "<Escape>")

    run(tk_root, about(tk_root), script)


def test_about_keyboard_changes_pages_and_scrolls_the_licence(tk_root: tk.Tk) -> None:
    def script(w: Any) -> None:
        w.book.select(2)
        text = w.pages["Licence"]
        w.update()
        key(text, "<Next>")
        w.update()
        assert text.yview()[0] > 0
        key(text, "<Home>")
        w.update()
        assert text.yview()[0] == 0
        key(text, "<Tab>")
        w.update()
        assert w.focus_get() is not text
        key(w, "<Return>")

    run(tk_root, about(tk_root), script)


def test_about_copies_name_and_version(tk_root: tk.Tk) -> None:
    def script(w: Any) -> None:
        key(w.copy, "<space>")
        assert w.clipboard_get() == "Ledger 2.1"
        assert "Copied" in w.message.cget("text")
        button(w, "Close").invoke()

    run(tk_root, about(tk_root), script)


def test_about_with_only_a_name_has_no_pages_and_takes_a_picture(tk_root: tk.Tk, tmp_path: Path) -> None:
    made = tk.PhotoImage(master=tk_root, width=400, height=200)
    made.put("#ff0000", to=(0, 0, 400, 200))
    made.write(tmp_path / "logo.png", format="png")

    def script(w: Any) -> None:
        assert w.book is None and not w.pages
        assert not any(isinstance(x, buttons.LinkLabel) for x in widgets(w))
        assert 0 < w.picture.width() <= 128 and w.picture.height() <= 128
        button(w, "Close").invoke()

    run(tk_root, sysdialogs.AboutDialog(tk_root, "Ledger", picture=tmp_path / "logo.png"), script)


@pytest.mark.parametrize(("options", "kind", "words"), [
    ({"name": "  "}, ValueError, "name"), ({"website": "file:///etc/passwd"}, ValueError, "website"),
    ({"picture": "/no/such/picture.png"}, ValueError, "picture"), ({"picture": 3}, TypeError, "picture"),
    ({"icon": "nope"}, ValueError, "icon"), ({"credits": 3}, TypeError, "credits"), ({"opener": "x"}, TypeError, "opener"),
])
def test_bad_about_arguments(tk_root: tk.Tk, options: dict, kind: type, words: str) -> None:
    with pytest.raises(kind, match=words):
        sysdialogs.AboutDialog(tk_root, **{"name": "Ledger", **options})


# -- PageSetup -----------------------------------------------------------------------------------


def test_page_setup_is_frozen_and_gives_sizes_in_millimetres() -> None:
    a4 = sysdialogs.PageSetup()
    assert (a4.paper, a4.landscape, a4.margins, a4.custom) == ("A4", False, (20.0, 20.0, 20.0, 20.0), None)
    assert a4.page_size == pytest.approx((210, 297), abs=0.01)
    assert sysdialogs.PageSetup("Letter", landscape=True).page_size == pytest.approx((279.4, 215.9))
    assert sysdialogs.PageSetup("Custom", custom=(100, 150)).page_size == pytest.approx((100, 150))
    with pytest.raises(dataclasses.FrozenInstanceError):
        a4.paper = "A5"  # type: ignore[misc]


@pytest.mark.parametrize(("options", "words"), [
    ({"paper": "B9"}, "paper"), ({"paper": "Custom"}, "custom"), ({"paper": "Custom", "custom": (10, 100)}, "custom"),
    ({"paper": "Custom", "custom": (100, 9000)}, "custom"), ({"margins": (1, 2, 3)}, "margins"), ({"margins": (-1, 0, 0, 0)}, "margins"),
    ({"margins": (float("nan"), 0, 0, 0)}, "margins"), ({"margins": (100, 0, 100, 0)}, "no room"), ({"margins": (0, 140, 0, 140)}, "no room"),
])
def test_page_setup_refuses_bad_values(options: dict, words: str) -> None:
    with pytest.raises(ValueError, match=words):
        sysdialogs.PageSetup(**options)


def test_page_setup_applies_to_a_document() -> None:
    document = print_layout.Document()
    sysdialogs.PageSetup("Custom", True, (10, 11, 12, 13), (100, 150)).apply(document)
    assert document.page_size == pytest.approx((pdf.mm(150), pdf.mm(100)))
    assert document.margins == pytest.approx(tuple(pdf.mm(v) for v in (10, 11, 12, 13)))
    sysdialogs.PageSetup("Legal").apply(document)
    assert document.paper == "Legal" and not document.landscape


def fill(w: Any, side: str, text: str) -> None:
    w.margins[("left", "top", "right", "bottom").index(side)].value = text


def test_page_setup_returns_what_was_chosen(tk_root: tk.Tk) -> None:
    def script(w: Any) -> None:
        w.paper.current(1)
        key(w.ways[1], "<space>")
        fill(w, "left", "12,5")
        button(w, "OK").invoke()

    result = run(tk_root, sysdialogs.PageSetupDialog(tk_root), script)
    assert result == sysdialogs.PageSetup("A5", True, (12.5, 20, 20, 20))


def test_untouched_values_come_back_exactly_and_cancel_gives_none(tk_root: tk.Tk) -> None:
    given = sysdialogs.PageSetup("Custom", False, (10.04, 20, 20, 20), (100.06, 150))
    assert run(tk_root, sysdialogs.PageSetupDialog(tk_root, given), lambda w: button(w, "OK").invoke()) == given
    assert run(tk_root, sysdialogs.PageSetupDialog(tk_root, given), lambda w: button(w, "Cancel").invoke()) is None
    assert run(tk_root, sysdialogs.PageSetupDialog(tk_root, given), lambda w: key(w, "<Escape>")) is None


def test_custom_size_fields_are_open_only_for_custom(tk_root: tk.Tk) -> None:
    def script(w: Any) -> None:
        assert w.width.state == "disabled" and w.width.value == "210"
        w.paper.current(1)
        assert (w.width.value, w.height.value) == ("148", "210")
        w.paper.current(4)
        assert w.width.state == "normal"
        w.width.value, w.height.value = "90", "120"
        key(w.width, "<Return>")

    assert run(tk_root, sysdialogs.PageSetupDialog(tk_root), script).custom == (90, 120)


@pytest.mark.parametrize(("side", "text", "words"), [
    ("left", "abc", "Left"), ("top", "", "Top"), ("right", "-1", "Right"), ("bottom", "300", "no room"), ("left", "nan", "Left"),
])
def test_ok_is_disabled_and_the_reason_shows_for_a_wrong_margin(tk_root: tk.Tk, side: str, text: str, words: str) -> None:
    def script(w: Any) -> None:
        fill(w, side, text)
        assert not button(w, "OK").enabled and words in w.message.cget("text")
        w.accept()
        assert w.winfo_exists()
        fill(w, side, "5")
        assert button(w, "OK").enabled and w.message.cget("text").strip() == ""
        button(w, "Cancel").invoke()

    run(tk_root, sysdialogs.PageSetupDialog(tk_root), script)


def box(preview: Any, tag: str) -> tuple[float, float, float, float]:
    preview.redraw()
    return tuple(preview.coords(tag))  # type: ignore[return-value]


def test_the_preview_follows_the_values(tk_root: tk.Tk) -> None:
    def script(w: Any) -> None:
        w.update()
        left, top, right, bottom = box(w.preview, "page")
        assert (right - left) / (bottom - top) == pytest.approx(210 / 297, abs=0.02)
        inner = box(w.preview, "margins")
        scale = (right - left) / 210
        assert inner[0] - left == pytest.approx(20 * scale, abs=1)
        fill(w, "left", "60")
        assert box(w.preview, "margins")[0] - left == pytest.approx(60 * scale, abs=1)
        w.ways[1].choose()
        left, top, right, bottom = box(w.preview, "page")
        assert (right - left) / (bottom - top) == pytest.approx(297 / 210, abs=0.02)
        fill(w, "left", "x")
        assert box(w.preview, "page") and not w.preview.coords("margins")
        button(w, "Cancel").invoke()

    run(tk_root, sysdialogs.PageSetupDialog(tk_root), script)


def test_a_wrong_page_setup_argument(tk_root: tk.Tk) -> None:
    with pytest.raises(TypeError, match="setup"):
        sysdialogs.PageSetupDialog(tk_root, "A4")  # type: ignore[arg-type]


# -- the classic styles --------------------------------------------------------------------------


def reliefs(root: tk.Tk, control: Any) -> set[tuple[str, str]]:
    """The fill and the relief of every box a control draws now."""
    root.update()
    root.__dict__.setdefault("_tkrad_paint", {}).clear()
    root.__dict__["_tkrad_paint_pixels"] = 0
    control.redraw()
    return {(k[4], k[-3]) for k in root.__dict__["_tkrad_paint"] if k[0] == "box"}


def lies_in(field: Any) -> list[str]:
    backing = field.backing
    return [str(backing.itemcget(item, "fill")) for item in backing.find_all()]


@pytest.mark.parametrize("style", STYLES)
def test_save_in_a_classic_style(tk_root: tk.Tk, folder: Path, style: str) -> None:
    theme.attach(tk_root, {"style": style})
    p = look.colours(tk_root)

    def script(w: Any) -> None:
        w.update()
        assert p["surface"] == "#ffffff"
        assert w.file_list.cget("background") == p["surface"]
        assert w.name_field.entry.cget("background") == p["surface"]
        assert w.name_field.backing.relief == "sunken" and p["border"] not in lies_in(w.name_field)[:1]
        w.name_field.value = "x"
        save = button(w, "Save")
        assert reliefs(tk_root, save) == {(p["window"], "raised")}
        save.event_generate("<Enter>")
        assert reliefs(tk_root, save) == {(p["window"], "raised")}, "nothing lights up"
        save.event_generate("<ButtonPress-1>", x=5, y=5)
        assert reliefs(tk_root, save) == {(p["window"], "pressed")}
        save.event_generate("<Leave>")
        save.event_generate("<ButtonRelease-1>", x=-5, y=-5)
        button(w, "Cancel").invoke()

    run(tk_root, saver(tk_root, folder), script)


@pytest.mark.parametrize("style", STYLES)
def test_about_in_a_classic_style(tk_root: tk.Tk, style: str) -> None:
    theme.attach(tk_root, {"style": style})
    p = look.colours(tk_root)

    def script(w: Any) -> None:
        w.update()
        assert reliefs(tk_root, w.copy) == {(p["window"], "raised")}
        text = w.pages["Licence"]
        assert text.cget("background") == p["surface"] == "#ffffff"
        assert w.boxes["Licence"].relief == "sunken"
        button(w, "Close").invoke()

    run(tk_root, about(tk_root), script)


@pytest.mark.parametrize("style", STYLES)
def test_page_setup_in_a_classic_style(tk_root: tk.Tk, style: str) -> None:
    theme.attach(tk_root, {"style": style})
    p = look.colours(tk_root)

    def script(w: Any) -> None:
        w.update()
        assert reliefs(tk_root, w.preview) == {(p["window"], "sunken")}
        w.preview.redraw()
        assert w.preview.itemcget("page", "fill") == p["surface"] == "#ffffff"
        assert reliefs(tk_root, button(w, "OK")) == {(p["window"], "raised")}
        button(w, "Cancel").invoke()

    run(tk_root, sysdialogs.PageSetupDialog(tk_root), script)


def test_the_colours_follow_a_change_of_style_while_open(tk_root: tk.Tk) -> None:
    attached = theme.attach(tk_root, {"style": "modern"})

    def script(w: Any) -> None:
        w.book.select(2)  # a page that is not shown has no size to draw at
        w.update()
        attached.set_style("win95")
        w.update()
        assert w.pages["Licence"].cget("background") == look.colours(tk_root)["surface"] == "#ffffff"
        box = w.boxes["Licence"]
        assert {box.type(item) for item in box.find_all()} == {"rectangle"}, "square edges, no rounded corner pictures"
        button(w, "Close").invoke()

    assert attached is not None
    run(tk_root, about(tk_root), script)


def test_a_double_click_under_the_rows_does_not_arm_the_next_click(tk_root: tk.Tk, folder: Path) -> None:
    def script(w: Any) -> None:
        w.update()
        low = w.file_list.winfo_height() - 3
        for _ in range(2):
            w.file_list.event_generate("<ButtonPress-1>", x=10, y=low, time=1000)
            w.file_list.event_generate("<ButtonRelease-1>", x=10, y=low, time=1000)
        click(w.file_list, 2)
        assert w.name_field.value == "b.txt" and not windows(w), "one click only picks the name"
        button(w, "Cancel").invoke()

    assert run(tk_root, saver(tk_root, folder), script) is None


def test_a_double_click_on_a_file_saves_over_it_after_asking(tk_root: tk.Tk, folder: Path) -> None:
    def script(w: Any) -> None:
        w.update()
        later(w, lambda over: next(x for x in widgets(over) if isinstance(x, ttk.Button) and x.cget("text") == "Replace").invoke())
        double(w.file_list, 2)

    assert run(tk_root, saver(tk_root, folder), script) == folder / "b.txt"


# -- review findings -----------------------------------------------------------------------------


def press_button(window: tk.Misc, text: str) -> None:
    next(x for x in widgets(window) if isinstance(x, ttk.Button) and x.cget("text") == text).invoke()


def clicks(rows: Any, row: int, count: int) -> None:
    """``count`` quick clicks at one place, as Tk counts them."""
    y = middle(rows, row)
    for number in range(count):
        rows.event_generate("<ButtonPress-1>", x=10, y=y, time=5000 + 60 * number)
        rows.event_generate("<ButtonRelease-1>", x=10, y=y, time=5000 + 60 * number)


def test_a_listed_file_without_an_extension_is_the_one_returned(tk_root: tk.Tk, tmp_path: Path) -> None:
    (tmp_path / "Makefile").write_text("m")
    asked: list[str] = []

    def script(w: Any) -> None:
        w.update()
        later(w, lambda over: (asked.extend(texts(over)), press_button(over, "Replace")))
        double(w.file_list, 0)

    dialog = sysdialogs.SaveDialog(tk_root, initialdir=tmp_path, filetypes=(("Make", ("*.mk", "Makefile")),))
    assert run(tk_root, dialog, script) == tmp_path / "Makefile"
    assert any('"Makefile"' in text for text in asked)


@pytest.mark.parametrize(("typed", "patterns"), [(".profile", "*.txt"), ("Makefile", "*.mk Makefile")])
def test_a_dotfile_or_a_name_the_type_matches_gets_no_extension(tk_root: tk.Tk, tmp_path: Path, typed: str, patterns: str) -> None:
    def script(w: Any) -> None:
        w.name_field.value = typed
        button(w, "Save").invoke()

    dialog = sysdialogs.SaveDialog(tk_root, initialdir=tmp_path, filetypes=(("Kind", patterns),))
    assert run(tk_root, dialog, script) == tmp_path / typed


@pytest.mark.parametrize(("names", "chosen"), [([" notes.txt", "notes.txt"], " notes.txt"), (["plan.txt "], "plan.txt ")])
def test_a_listed_name_keeps_the_spaces_at_its_ends(tk_root: tk.Tk, tmp_path: Path, names: list[str], chosen: str) -> None:
    for name in names:
        (tmp_path / name).write_text("x")
    asked: list[str] = []

    def script(w: Any) -> None:
        w.update()
        later(w, lambda over: (asked.extend(texts(over)), press_button(over, "Replace")))
        double(w.file_list, w.file_list.rows.index(chosen))

    assert run(tk_root, sysdialogs.SaveDialog(tk_root, initialdir=tmp_path), script) == tmp_path / chosen
    assert any(f'"{chosen}"' in text for text in asked)


@pytest.mark.parametrize("count", [3, 4])
@pytest.mark.parametrize("inside", ["b/c/x", "f.txt"])
def test_a_triple_click_opens_one_folder_and_leaves_the_next_alone(tk_root: tk.Tk, tmp_path: Path, inside: str, count: int) -> None:
    (tmp_path / "a" / inside).parent.mkdir(parents=True)
    (tmp_path / "a" / inside).write_text("x")

    def script(w: Any) -> None:
        w.update()
        clicks(w.file_list, 0, count)
        assert w.folder == tmp_path / "a"
        assert w.name_field.value == "keep" and not windows(w)
        w.file_list.event_generate("<ButtonPress-1>", x=10, y=middle(w.file_list, 0), time=90000)
        w.file_list.event_generate("<ButtonRelease-1>", x=10, y=middle(w.file_list, 0), time=90000)
        if inside == "f.txt":
            assert w.name_field.value == "f.txt", "a later single click still picks"
        button(w, "Cancel").invoke()

    run(tk_root, sysdialogs.SaveDialog(tk_root, initialdir=tmp_path, initialfile="keep"), script)


def test_a_long_description_scrolls_and_the_window_stays_on_the_screen(tk_root: tk.Tk) -> None:
    description = "line of text\n" * 80 + "the end"

    def script(w: Any) -> None:
        w.update()
        assert w.winfo_reqheight() < w.winfo_screenheight()
        close = button(w, "Close")
        assert close.winfo_rooty() + close.winfo_height() <= w.winfo_screenheight()
        text = next(x for x in widgets(w) if isinstance(x, tk.Text))
        assert text.get("1.0", "end-1c") == description
        key(text, "<End>")
        w.update()
        assert text.yview()[1] == 1
        close.invoke()

    run(tk_root, sysdialogs.AboutDialog(tk_root, "Ledger", description=description), script)


def test_a_long_website_does_not_widen_the_window(tk_root: tk.Tk) -> None:
    address = "https://nile.works/" + "a" * 400
    opened: list[str] = []

    def script(w: Any) -> None:
        w.update()
        assert w.winfo_reqwidth() < 700
        next(x for x in widgets(w) if isinstance(x, buttons.LinkLabel)).activate()
        assert opened == [address]
        button(w, "Close").invoke()

    run(tk_root, sysdialogs.AboutDialog(tk_root, "Ledger", website=address, opener=opened.append), script)


def test_a_custom_paper_wider_than_tall_is_refused(tk_root: tk.Tk) -> None:
    with pytest.raises(ValueError, match="landscape"):
        sysdialogs.PageSetup("Custom", custom=(300, 200))
    assert sysdialogs.PageSetup("Custom", custom=(200, 200)).page_size == pytest.approx((200, 200))

    def script(w: Any) -> None:
        w.paper.current(4)
        w.width.value, w.height.value = "300", "200"
        assert not button(w, "OK").enabled and "Landscape" in w.message.cget("text")
        w.width.value, w.height.value = "200", "300"
        w.ways[1].choose()
        assert w.check().page_size == pytest.approx((300, 200))
        button(w, "Cancel").invoke()

    run(tk_root, sysdialogs.PageSetupDialog(tk_root), script)


def test_alt_up_goes_to_the_parent_from_the_name_field(tk_root: tk.Tk, folder: Path) -> None:
    def script(w: Any) -> None:
        key(w.name_field, "<Alt-Up>")
        assert w.folder == folder
        button(w, "Cancel").invoke()

    run(tk_root, sysdialogs.SaveDialog(tk_root, initialdir=folder / "apps"), script)


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="needs a symbolic link")
def test_it_asks_before_replacing_a_link_that_leads_nowhere(tk_root: tk.Tk, folder: Path) -> None:
    (folder / "gone.txt").symlink_to(folder / "missing" / "file")
    asked: list[str] = []

    def script(w: Any) -> None:
        w.name_field.value = "gone.txt"
        later(w, lambda over: (asked.extend(texts(over)), press_button(over, "Cancel")))
        button(w, "Save").invoke()
        assert any("gone.txt" in text for text in asked)
        button(w, "Cancel").invoke()

    assert run(tk_root, saver(tk_root, folder), script) is None


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root writes anywhere")
def test_a_read_only_file_is_refused(tk_root: tk.Tk, folder: Path) -> None:
    (folder / "b.txt").chmod(0o400)

    def script(w: Any) -> None:
        w.name_field.value = "b.txt"
        later(w, lambda over: press_button(over, "Cancel"))  # so a missing refusal fails here and does not hang
        button(w, "Save").invoke()
        assert "read only" in w.message.cget("text")
        button(w, "Cancel").invoke()

    assert run(tk_root, saver(tk_root, folder), script) is None


def test_the_offered_name_is_selected_without_its_extension(tk_root: tk.Tk, folder: Path) -> None:
    def script(w: Any) -> None:
        w.update()
        entry = w.name_field.entry
        assert (entry.index("sel.first"), entry.index("sel.last"), entry.index("insert")) == (0, 5, 5)
        button(w, "Cancel").invoke()

    run(tk_root, saver(tk_root, folder, initialfile="notes.txt"), script)
