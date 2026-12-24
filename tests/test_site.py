"""The website: its code samples run, and what it links to is there."""

from __future__ import annotations

import importlib
import pkgutil
import re
import tkinter as tk
from html.parser import HTMLParser
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

import tkraft
from tkraft import theme

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"


class Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.samples: list[str] = []
        self.links: list[str] = []
        self.ids: list[str] = []
        self.pictures: list[dict[str, str | None]] = []
        self._inside = False
        self.feed((SITE / "index.html").read_text(encoding="utf-8"))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        found = dict(attrs)
        self.links += [str(found[name]) for name in ("src", "href") if name in found]
        self.ids += [str(found["id"])] if "id" in found else []
        self.pictures += [found] if tag == "img" else []
        if tag == "code" and "data-run" in found:
            self._inside = True
            self.samples.append("")

    def handle_endtag(self, tag: str) -> None:
        self._inside = self._inside and tag != "code"

    def handle_data(self, data: str) -> None:
        if self._inside:
            self.samples[-1] += data


PAGE = Page()


@pytest.mark.parametrize("sample", PAGE.samples, ids=lambda text: text.strip().splitlines()[-1][:40])
def test_a_code_sample_runs(sample: str, tk_root: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[Any] = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: errors.append(error))
    monkeypatch.setattr(tk.Tk, "mainloop", lambda _root, _n=0: None)
    whole = "tk.Tk()" in sample
    if whole:
        monkeypatch.setattr(tk, "Tk", lambda: tk_root)
    else:
        theme.attach(tk_root, {"mode": "light"})
    exec(compile(sample, "sample", "exec"), {"root": tk_root})  # noqa: S102
    tk_root.deiconify()
    tk_root.update()
    assert errors == [] and tk_root.winfo_children()


def test_every_link_and_picture_is_there() -> None:
    assert len(PAGE.samples) > 15 and len(PAGE.ids) == len(set(PAGE.ids))
    for link in PAGE.links:
        if link.startswith("#"):
            assert link[1:] in PAGE.ids, link
        elif link.startswith("__REPOSITORY__"):
            assert (ROOT / link.removeprefix("__REPOSITORY__").removeprefix("/blob/HEAD").lstrip("/")).exists(), link
        else:
            assert (SITE / link).is_file(), link
    assert all(picture.get("alt") and picture.get("width") and picture.get("height") for picture in PAGE.pictures)


def test_the_size_of_the_editor_example_is_the_one_on_the_page() -> None:
    lines = len((ROOT / "examples" / "workbench.py").read_text(encoding="utf-8").splitlines())
    assert f"A Python editor in {lines} lines" in (SITE / "index.html").read_text(encoding="utf-8")


def test_each_style_of_the_library_has_its_picture_in_the_styles_section() -> None:
    page = (SITE / "index.html").read_text(encoding="utf-8")
    section = page[page.index('<section id="styles">'):]
    section = section[:section.index("</section>")]
    for style in theme.STYLES:
        names = [f"style-{style}-light", f"style-{style}-dark"] if style == "modern" else [f"style-{style}"]
        for name in names:
            assert f'src="shots/{name}.webp"' in section and (SITE / "shots" / f"{name}.webp").is_file(), name


def test_every_example_program_is_listed() -> None:
    programs = sorted(path.name for path in (ROOT / "examples").glob("*.py") if path.name != "launcher.py")
    missing = [name for name in programs if f"__REPOSITORY__/blob/HEAD/examples/{name}" not in PAGE.links]
    assert programs and not missing


SHOWN = {"sheet": ["sheet"], "ribbon": ["ribbon"], "scene": ["scene"], "nodes": ["nodes"], "propgrid": ["propgrid"],
         "database": ["runtime", "lookup"], "markdown": ["markdown"], "accordion": ["panes"]}  # a picture and the modules it is of


@pytest.mark.parametrize("picture", SHOWN)
def test_a_component_is_shown_in_both_appearances_with_a_sample(picture: str) -> None:
    for mode in ("light", "dark"):
        assert f"shots/{picture}-{mode}.webp" in PAGE.links
    for module in SHOWN[picture]:
        assert any(re.search(rf"tkraft\.{module} import|from tkraft import [\w, ]*\b{module}\b", sample) for sample in PAGE.samples), module


# The index of all components is checked against the code, so that it cannot fall behind.

INTERNAL = {  # modules with nothing that a program is meant to use by its own name
    "cells": "the panel, hover and cell editor shared by the grid, the trees and the lists",
    "chart_data": "numbers behind Chart, which hands on Series under its own name",
    "chart_input": "mouse and keyboard of Chart, its base class",
    "chart_paint": "draws the parts of a Chart on the canvas",
    "chart_plot": "the chart kinds with axes",
    "chart_round": "the round chart kinds",
    "chart_scale": "axis arithmetic of Chart",
    "chart_scene": "the parts a Chart consists of before they are drawn",
    "chart_svg": "what Chart writes as SVG",
    "code_buffer": "the lines of a CodeEditor",
    "code_complete": "the suggestions of a CodeEditor",
    "code_fold": "folding in a CodeEditor",
    "code_language": "colouring and folding rules of a CodeEditor",
    "code_margin": "the margin of a CodeEditor",
    "code_marker": "the marked problems of a CodeEditor",
    "code_paint": "colouring the lines of a CodeEditor",
    "ctl": "the base class of the drawn controls",
    "fieldbox": "the box that fields and pickers are built from",
    "grid_columns": "the column part of DataGrid",
    "grid_export": "the CSV and clipboard part of DataGrid",
    "grid_groups": "the grouping part of DataGrid",
    "look": "colours and drop-down windows shared by the views",
    "overlay": "shared by floating and navigation components",
    "paint": "smooth shapes as images, used to draw the controls",
    "skin": "the ttk styles that theme installs",
}

PART_OF = {  # a public widget class that is a part of a component in the index
    "docking.DockPanel": "docking.DockArea",
    "mdi.MdiChild": "mdi.MdiArea",
    "mdi.MdiButtons": "mdi.MdiArea",
    "press.Drawn": "press.Button",  # the two base classes of Button and IconButton
    "press.Pressable": "press.Button",
    "rebar.Band": "rebar.CoolBar",
    "ribbon.RibbonButton": "ribbon.Ribbon",
    "ribbon.RibbonGallery": "ribbon.Ribbon",
    "ribbon.RibbonGroup": "ribbon.Ribbon",
    "ribbon.QuickAccess": "ribbon.Ribbon",
    "window.StatusPanel": "window.StatusBar",
}


def index_entries() -> list[str]:
    page = (SITE / "index.html").read_text(encoding="utf-8")
    section = page[page.index('<section id="all">'):]
    section = section[:section.index("</section>")]
    names = re.findall(r"<li><code>(\w+\.\w+)</code>", section)
    assert len(names) == section.count("<li"), "every line of the index starts with <code>module.Name</code>"
    return names


def modules() -> dict[str, ModuleType]:
    return {found.name: importlib.import_module(f"tkraft.{found.name}") for found in pkgutil.iter_modules(tkraft.__path__)}


def widgets_and_dialogs(name: str, module: ModuleType) -> list[str]:
    public = getattr(module, "__all__", None)
    return [f"{name}.{label}" for label, found in vars(module).items()
            if isinstance(found, type) and found.__module__ == module.__name__ and not label.startswith("_")
            and (public is None or label in public)
            and (issubclass(found, tk.Misc) or label.endswith(("Dialog", "MessageBox")))]


def test_every_name_in_the_index_is_in_the_module_it_gives() -> None:
    entries, found = index_entries(), modules()
    assert len(entries) == len(set(entries))
    wrong = [entry for entry in entries
             if (module := found.get(entry.split(".")[0])) is None
             or getattr(getattr(module, entry.split(".")[1], None), "__module__", None) != module.__name__]
    assert not wrong


def test_every_module_is_in_the_index_or_internal() -> None:
    listed, found = {entry.split(".")[0] for entry in index_entries()}, set(modules())
    assert not found - listed - set(INTERNAL), "not in the index"
    assert not set(INTERNAL) - found and not set(INTERNAL) & listed, "stale in INTERNAL"


def test_every_widget_and_dialog_is_in_the_index_or_part_of_one_that_is() -> None:
    entries = set(index_entries())
    classes = {label for name, module in modules().items() if name not in INTERNAL for label in widgets_and_dialogs(name, module)}
    assert not classes - entries - set(PART_OF), "not in the index"
    assert not set(PART_OF) - classes and not set(PART_OF) & entries, "stale in PART_OF"
    assert not set(PART_OF.values()) - entries, "an owner is not in the index"
