"""The website: its code samples run, and what it links to is there."""

from __future__ import annotations

import tkinter as tk
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest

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


@pytest.mark.parametrize("module", ["sheet", "ribbon", "scene", "nodes"])
def test_a_component_is_shown_in_both_appearances_with_a_sample(module: str) -> None:
    for mode in ("light", "dark"):
        assert f"shots/{module}-{mode}.webp" in PAGE.links
    assert any(f"tkraft.{module} import" in sample for sample in PAGE.samples)
