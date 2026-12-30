"""The website: its code samples run, and what it links to is there."""

from __future__ import annotations

import gc
import importlib
import importlib.util
import json
import pkgutil
import re
import sys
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


def load_builder() -> ModuleType:
    sys.path.insert(0, str(ROOT / "scripts"))
    spec = importlib.util.spec_from_file_location("build_site", ROOT / "scripts" / "build_site.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BUILDER = load_builder()


class Page(HTMLParser):
    def __init__(self, text: str) -> None:
        super().__init__()
        self.text = text
        self.samples: list[str] = []
        self.links: list[str] = []
        self.ids: list[str] = []
        self.pictures: list[dict[str, str | None]] = []
        self.headings = 0
        self._inside = False
        self.feed(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        found = dict(attrs)
        self.links += [str(found[name]) for name in ("src", "href", "action") if name in found]
        self.ids += [str(found["id"])] if "id" in found else []
        self.pictures += [found] if tag == "img" else []
        self.headings += tag == "h1"
        if tag == "code" and "data-run" in found:
            self._inside = True
            self.samples.append("")

    def handle_endtag(self, tag: str) -> None:
        self._inside = self._inside and tag != "code"

    def handle_data(self, data: str) -> None:
        if self._inside:
            self.samples[-1] += data


PAGES = {name: Page(text) for name, text in BUILDER.pages().items()}
gc.freeze()  # the parsed source stays in memory: tk_root collects after each test and need not walk it every time
SAMPLES = [pytest.param(sample, id=f"{name}-{number}") for name, page in PAGES.items() for number, sample in enumerate(page.samples)]


@pytest.mark.parametrize("sample", SAMPLES)
def test_a_code_sample_runs(sample: str, tk_root: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    errors: list[Any] = []
    monkeypatch.chdir(tmp_path)
    for name in ("XDG_CONFIG_HOME", "APPDATA", "HOME"):  # a sample that saves settings must not touch those of the user
        monkeypatch.setenv(name, str(tmp_path))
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
    printed = capsys.readouterr().out.splitlines()
    promised = re.findall(r"^\s*print\(.*\)  # (.+)$", sample, re.M)
    assert [line for line in promised if line not in printed] == [], f"a comment gives another output than {printed}"


@pytest.mark.parametrize("name", PAGES)
def test_every_link_and_picture_of_a_page_is_there(name: str) -> None:
    page = PAGES[name]
    assert page.headings == 1 and len(page.ids) == len(set(page.ids)) and "{{" not in page.text
    for link in page.links:
        file, _, part = link.partition("#")
        if link.startswith("__REPOSITORY__"):
            assert (ROOT / link.removeprefix("__REPOSITORY__").removeprefix("/blob/HEAD").lstrip("/")).exists(), link
        elif not file or file in PAGES:
            assert not part or part in PAGES[file or name].ids, link
        else:
            assert file == "search.js" or (SITE / file).is_file(), link
    assert all("alt" in picture and picture.get("width") and picture.get("height") for picture in page.pictures)


def test_every_page_is_in_a_menu_and_every_component_page_has_a_sample() -> None:
    menu = set(PAGES["components.html"].links)
    assert not set(PAGES) - menu
    assert [name for name in index_entries() if f"{name}.html" not in PAGES] == []
    assert [page for page in BUILDER.COMPONENTS if not PAGES[f"{page}.html"].samples] == []
    assert {path.stem for path in (SITE / "pages").glob("*.html")} == set(BUILDER.COMPONENTS) | set(BUILDER.OTHERS), "a page that no menu names"


def test_the_search_leads_to_every_component() -> None:
    found = json.loads(BUILDER.search_data().removeprefix("window.COMPONENTS = ").rstrip().removesuffix(";"))
    assert [name for name, *_ in found] == index_entries()
    for name, about, link, _title in found:
        assert about and link == f"{name}.html" and link in PAGES and link in PAGES["components.html"].links


def test_every_text_of_the_reference_reaches_a_page() -> None:
    api, names = BUILDER.api, index_entries()
    shown = {*names, *(part for name in names for part in api.parts_of(name))}
    shown |= {item.owner for name in shown for item in api.component(name).members}  # what a component has from a class it is made from
    written = {f"{path.stem}.{short}" for path in (SITE / "reference").glob("*.toml") for short in api.texts(path.stem)}
    assert written - shown == set()


@pytest.mark.parametrize("module", sorted({name.partition(".")[0] for name in BUILDER.entries()} | {path.stem for path in (SITE / "reference").glob("*.toml")}))
def test_the_reference_describes_what_the_source_has_and_nothing_else(module: str) -> None:
    api = BUILDER.api
    names = [name for name in index_entries() if name.partition(".")[0] == module]
    assert [line for name in names for line in api.missing(name)] == []
    assert api.surplus(module) == []
    assert [name for name in names if not (api.text_for(name).get("guide") and api.text_for(name).get("sample"))] == []


def test_the_size_of_a_picture_is_the_one_in_its_file() -> None:
    image = pytest.importorskip("PIL.Image")
    for path in sorted((SITE / "shots").glob("*.webp")):
        with image.open(path) as picture:
            assert BUILDER.size_of(path) == picture.size, path.name


def test_the_website_is_built_again_over_an_old_one_but_never_over_other_files(tmp_path: Path) -> None:
    out = tmp_path / "site"
    for _time in range(2):
        assert BUILDER.build(out, "https://github.com/someone/kit") == len(PAGES)
    text = (out / "grid.DataGrid.html").read_text(encoding="utf-8")
    assert "__REPOSITORY__" not in text and "https://github.com/someone/kit/blob/HEAD/src/tkraft/grid.py" in text
    assert (out / "search.js").is_file() and (out / "style.css").is_file() and not (out / "pages").exists()
    kept = tmp_path / "work"
    kept.mkdir()
    (kept / "notes.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(SystemExit, match="something that is not this website"):
        BUILDER.build(kept, "")
    assert (kept / "notes.txt").read_text(encoding="utf-8") == "mine"


def test_the_size_of_the_editor_example_is_the_one_on_the_page() -> None:
    lines = len((ROOT / "examples" / "workbench.py").read_text(encoding="utf-8").splitlines())
    assert f"A Python editor in {lines} lines" in PAGES["examples.html"].text


def test_each_style_of_the_library_has_its_picture() -> None:
    for style in theme.STYLES:
        for name in [f"style-{style}-light", f"style-{style}-dark"] if style == "modern" else [f"style-{style}"]:
            assert f"shots/{name}.webp" in PAGES["styles.html"].links and style in PAGES["styles.html"].ids


def test_every_example_program_is_listed() -> None:
    programs = sorted(path.name for path in (ROOT / "examples").glob("*.py") if path.name != "launcher.py")
    missing = [name for name in programs if f"__REPOSITORY__/blob/HEAD/examples/{name}" not in PAGES["examples.html"].links]
    assert programs and not missing


# The index of all components is checked against the code, so that it cannot fall behind.

INTERNAL = {  # modules with nothing that a program is meant to use by its own name
    "agenda_resources": "the views of Agenda with people or rooms side by side",
    "agenda_series": "the repeating events of an Agenda",
    "cells": "the panel, hover and cell editor shared by the grid, the trees and the lists",
    "chart_data": "numbers behind Chart, which hands on Series under its own name",
    "chart_input": "mouse and keyboard of Chart, its base class",
    "chart_kinds": "the funnel, waterfall and box plot kinds of Chart",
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
    "textsearch": "the search that DataTree, TreeTable and ListView share",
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
    lines = sum(page.text.count("<li id=") for name, page in PAGES.items() if name != "components.html")
    names = list(BUILDER.entries())
    assert len(names) == lines, "every line of a reference list is <li><code>module.Name</code> what it does</li>"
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
