"""Expression bindings, database paths and help links refuse hostile input."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path

import pytest

from tkraft.bind import Binder, BindingError
from tkraft.help import ContextHelp
from tkraft.runtime import DataSource, DataSourceError


class Form(tk.Frame):
    def __init__(self, root: tk.Tk) -> None:
        super().__init__(root)
        self.pack()
        self.name_entry = tk.Entry(self)
        self.name_entry.pack()


def test_expression_cannot_run_imports_or_dunders(tk_root: tk.Tk) -> None:
    form = Form(tk_root)
    binder = Binder(form)
    ok = tk.Button(form, text="OK")
    form.ok_button = ok
    with pytest.raises(BindingError):
        binder.expression(ok, "enabled", "__import__('os').system('true')")
    with pytest.raises(BindingError):
        binder.expression(ok, "enabled", "self.__class__")
    binder.expression(ok, "enabled", "self.name_entry.value != ''")
    binder.start()
    assert str(ok.cget("state")) == "disabled"


def test_database_path_cannot_leave_the_search_folders(tmp_path: Path) -> None:
    source = DataSource(database="../../../tmp/evil.sqlite", table="items", base_dir=str(tmp_path))
    with pytest.raises(DataSourceError):
        source.search_paths()
    nested = DataSource(database="data/app.sqlite", table="items", base_dir=str(tmp_path))
    paths = nested.search_paths()
    assert paths
    assert all(".." not in Path(path).parts for path in paths)


def test_help_markdown_links_stay_inside_the_help_folder(tk_root: tk.Tk, tmp_path: Path) -> None:
    folder = tmp_path / "help"
    folder.mkdir()
    (folder / "intro.md").write_text("[outside](../../etc/passwd)\n[web](https://example.com)\n", encoding="utf-8")
    opened: list[str] = []
    helper = ContextHelp(tk_root, folder=str(folder), format="md")
    helper.opener = opened.append
    helper.show_topic("intro")
    tk_root.update()
    viewer = helper._viewers[-1]
    view = next(child for child in viewer.winfo_children() if hasattr(child, "links"))
    for tag in view.links:
        view._follow(tag)
    assert opened == ["https://example.com"]


def test_a_nested_help_link_opens_the_nested_page(tk_root: tk.Tk, tmp_path: Path) -> None:
    folder = tmp_path / "help"
    nested = folder / "topics"
    nested.mkdir(parents=True)
    (folder / "intro.md").write_text("[more](topics/more.md)\n", encoding="utf-8")
    (nested / "more.md").write_text("NESTED_CONTENT_UNIQUE\n", encoding="utf-8")
    (folder / "more.md").write_text("ROOT_CONTENT_WRONG\n", encoding="utf-8")
    helper = ContextHelp(tk_root, folder=str(folder), format="md")
    helper.show_topic("intro")
    tk_root.update()
    viewer = helper._viewers[-1]
    view = next(child for child in viewer.winfo_children() if hasattr(child, "links"))
    view._follow(next(iter(view.links)))
    tk_root.update()
    opened = helper._viewers[-1]
    shown = next(child for child in opened.winfo_children() if hasattr(child, "text"))
    assert "NESTED_CONTENT_UNIQUE" in shown.text
    assert "ROOT_CONTENT_WRONG" not in shown.text


def test_expression_refuses_power_that_can_freeze_the_ui(tk_root: tk.Tk) -> None:
    form = Form(tk_root)
    binder = Binder(form)
    ok = tk.Button(form, text="OK")
    with pytest.raises(BindingError):
        binder.expression(ok, "enabled", "9**9**9")
