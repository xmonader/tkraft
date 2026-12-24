"""What the source says about a component: its options, members, handlers and events. Read, never imported.

    python scripts/api.py buttons        # what site/reference/buttons.toml still has to describe, and what is wrong in it

Names, types and defaults always come from the source, and so does the text where a method has a docstring. The rest is in
``site/reference/<module>.toml``, one table for each class or function. Standard library only.
"""

from __future__ import annotations

import ast
import functools
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src" / "tkraft"
TEXTS = ROOT / "site" / "reference"
SKIP = {"self", "cls", "master", "parent"}
INNER = {"draw", "redraw", "px", "font", "configure", "config", "cget", "keys", "destroy", "apply_palette", "use_design_size", "restyle", "natural", "press", "show_sample", "palette", "invalidate", "part_at"}  # for the author of a control, or as in every Tk widget
FOR_AUTHORS = {"ctl.Control": {"state", "enabled", "set_enabled"}, "press.Drawn": set(), "cells.Panel": set(), "press.Pressable": {"invoke"}}  # what a user needs of a base class
PLAIN = re.compile(r"\b(crucial|vital|essential|robust|seamless|powerful|comprehensive|cutting-edge|game-changer|leverag\w+|utiliz\w+|delve|elevate|empower|simply|obviously|clearly|trivially|just|TODO|placeholder text here)\b|[\u2013\u2014]| - ", re.I)
EVENT = re.compile(r"<<[A-Z]\w+>>")


@dataclass
class Item:
    """One thing a program can use: ``owner`` is the class that defines it, as module.Class."""

    name: str
    owner: str
    kind: str  # option, property, method, handler, event
    type: str = ""
    default: str | None = None
    doc: str = ""
    settable: bool = False


@dataclass
class Component:
    name: str
    doc: str
    is_class: bool
    options: list[Item] = field(default_factory=list)
    members: list[Item] = field(default_factory=list)
    live: list[str] = field(default_factory=list)  # the options that are attributes as well


@functools.cache
def tree(module: str) -> ast.Module:
    return ast.parse((SOURCE / f"{module}.py").read_text(encoding="utf-8"))


@functools.cache
def definition(module: str, name: str) -> tuple[str, ast.ClassDef | ast.FunctionDef] | None:
    """Where a name of a module is defined, following ``from .other import name``."""
    for node in tree(module).body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef)) and node.name == name:
            return module, node
        if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module and (SOURCE / f"{node.module}.py").is_file():
            for alias in node.names:
                if (alias.asname or alias.name) == name:
                    return definition(node.module, alias.name)
    return None


@functools.cache
def modules_named(module: str) -> dict[str, str]:
    """The modules of the library by the names a module gives them."""
    return {alias.asname or alias.name: alias.name for node in ast.walk(tree(module)) if isinstance(node, ast.ImportFrom) and node.level == 1 and not node.module for alias in node.names}


def family(module: str, node: ast.ClassDef) -> list[tuple[str, ast.ClassDef]]:
    """The class and those of the library it is made from, nearest first."""
    found = [(module, node)]
    for base in node.bases:
        base = base.value if isinstance(base, ast.Subscript) else base
        target = None
        if isinstance(base, ast.Name):
            target = definition(module, base.id)
        elif isinstance(base, ast.Attribute) and isinstance(base.value, ast.Name):
            other = modules_named(module).get(base.value.id)
            target = definition(other, base.attr) if other and (SOURCE / f"{other}.py").is_file() else None
        if target and isinstance(target[1], ast.ClassDef):
            found += [item for item in family(target[0], target[1]) if item not in found]
    return found


def text_of(node: ast.AST | None) -> str:
    return ast.unparse(node) if node is not None else ""


def first_part(node: Any) -> str:
    return " ".join((ast.get_docstring(node) or "").split("\n\n")[0].split())


def options_of(node: ast.FunctionDef, owner: str) -> list[Item]:
    given = node.args
    plain = [*given.posonlyargs, *given.args]
    defaults: list[ast.expr | None] = [None] * (len(plain) - len(given.defaults)) + list(given.defaults)
    pairs = [*zip(plain, defaults, strict=True), *zip(given.kwonlyargs, given.kw_defaults, strict=True)]
    found = [Item(one.arg, owner, "option", text_of(one.annotation), text_of(default) if default is not None else None) for one, default in pairs if one.arg not in SKIP and not one.arg.startswith("_")]
    return found + [Item(sign + one.arg, owner, "option", text_of(one.annotation)) for sign, one in (("*", given.vararg), ("**", given.kwarg)) if one]


def is_data(node: ast.ClassDef) -> bool:
    return any("dataclass" in text_of(mark) for mark in node.decorator_list)


def fields_of(node: ast.ClassDef, owner: str) -> list[Item]:
    return [Item(line.target.id, owner, "option", text_of(line.annotation), text_of(line.value) if line.value is not None else None)
            for line in node.body if isinstance(line, ast.AnnAssign) and isinstance(line.target, ast.Name) and not line.target.id.startswith("_")]


def members_of(node: ast.ClassDef, owner: str) -> list[Item]:
    found: dict[str, Item] = {}
    for line in node.body:
        if not isinstance(line, (ast.FunctionDef, ast.AsyncFunctionDef)) or line.name.startswith("_") or line.name in INNER:
            continue
        marks = [text_of(mark) for mark in line.decorator_list]
        if f"{line.name}.setter" in marks:
            if line.name in found:
                found[line.name].settable = True
        elif any(mark in ("property", "functools.cached_property") for mark in marks):
            found[line.name] = Item(line.name, owner, "property", text_of(line.returns), doc=first_part(line))
        elif not any(mark.endswith((".getter", ".deleter", "overload")) for mark in marks):
            given = text_of(line.args)
            given = re.sub(r"^(self|cls)(, )?", "", given)
            found[line.name] = Item(line.name, owner, "method", f"({given})" + (f" -> {text_of(line.returns)}" if text_of(line.returns) not in ("", "None") else ""), doc=first_part(line))
    for line in node.body:  # a handler declared for the class
        if isinstance(line, ast.AnnAssign) and isinstance(line.target, ast.Name) and line.target.id.startswith("on_"):
            found[line.target.id] = Item(line.target.id, owner, "handler", text_of(line.annotation).removesuffix(" | None"), settable=True)
    for line in ast.walk(node):
        target = line.target if isinstance(line, ast.AnnAssign) else line.targets[0] if isinstance(line, ast.Assign) else None
        if isinstance(target, ast.Attribute) and text_of(target.value) == "self" and target.attr not in found and not target.attr.startswith("_") \
                and (target.attr.startswith("on_") or isinstance(line, ast.AnnAssign) and text_of(line.annotation).startswith("Callable")):
            found[target.attr] = Item(target.attr, owner, "handler", text_of(line.annotation).removesuffix(" | None") if isinstance(line, ast.AnnAssign) else "", settable=True)
        if isinstance(line, ast.Call) and isinstance(line.func, ast.Attribute) and line.func.attr in ("event_generate", "announce", "_announce", "_tell", "_notify"):
            for name in EVENT.findall(" ".join(text_of(given) for given in line.args)):
                found.setdefault(name, Item(name, owner, "event"))
    allowed = FOR_AUTHORS.get(owner)
    return [item for item in found.values() if (allowed is None or item.name in allowed) and not item.name.startswith("tkrad") and not re.search(r"\b_[A-Z]", item.type)]


@functools.cache
def component(name: str) -> Component:
    """What there is to say about ``module.Name``."""
    module, _, short = name.partition(".")
    target = definition(module, short)
    if target is None:
        raise ValueError(f"{name} is not a class or function of the library")
    where, node = target
    own = f"{where}.{node.name}"
    if isinstance(node, ast.FunctionDef):
        return Component(name, first_part(node), False, options_of(node, own))
    result = Component(name, first_part(node), True)
    known: set[str] = set()
    for place, one in family(where, node):
        owner = f"{place}.{one.name}"
        start = next((line for line in one.body if isinstance(line, ast.FunctionDef) and line.name == "__init__"), None)
        if not result.options and start is not None:
            result.options = options_of(start, owner)
        elif is_data(one):
            result.options = [item for item in fields_of(one, owner) if item.name not in {had.name for had in result.options}] + result.options
        live = {text_of(line.targets[0]) for line in one.body if isinstance(line, ast.Assign) and isinstance(line.value, ast.Call) and text_of(line.value.func).endswith("Option")}
        result.live += [item.name for item in result.options if item.name in live and item.name not in result.live]
        members = members_of(one, owner)
        result.members += [item for item in members if item.name not in known]
        known |= {item.name for item in members}
    return result


@functools.cache
def texts(module: str) -> dict[str, Any]:
    path = TEXTS / f"{module}.toml"
    return tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def described(item: Item) -> str:
    """The text for an item: what the text file says about it, otherwise its docstring."""
    module, _, owner = item.owner.partition(".")
    part = "options" if item.kind == "option" else "members"
    return str(texts(module).get(owner, {}).get(part, {}).get(item.name.lstrip("*"), "")) or item.doc


def text_for(name: str) -> dict[str, Any]:
    """The table of a component in its text file: guide, sample, parts, options, members."""
    module, _, short = name.partition(".")
    return dict(texts(module).get(short, {}))


def parts_of(name: str) -> list[str]:
    """The helper classes of a component, and those of the helper classes, each once."""
    found: list[str] = []
    waiting = list(text_for(name).get("parts", []))
    while waiting:
        part = waiting.pop(0)
        if part not in found and part != name:
            found.append(part)
            waiting += text_for(part).get("parts", [])
    return found


def missing(name: str, inner: bool = False) -> list[str]:
    """The items of a component and of its parts that nothing describes."""
    whole = component(name)
    helpers = [] if inner else parts_of(name)
    return [line for part in helpers for line in missing(part, True)] + [f"{item.owner} {'options' if item.kind == 'option' else 'members'}: {item.name.lstrip('*')}   # {item.kind} {item.type}{f' = {item.default}' if item.default is not None else ''}"
            for item in [*whole.options, *whole.members] if not described(item)]


@functools.cache
def words_near(module: str) -> set[str]:
    """Every name in a module and in the modules it uses, with those of Python and Tk: what a text may put in backticks."""
    import builtins
    import tkinter
    from tkinter import ttk

    near = {module} | {other for other in modules_named(module).values()} | {node.module for node in ast.walk(tree(module)) if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module}
    text = " ".join((SOURCE / f"{name}.py").read_text(encoding="utf-8") for name in near if (SOURCE / f"{name}.py").is_file())
    return set(re.findall(r"\w+", text)) | {*dir(builtins), *dir(tkinter), *dir(tkinter.Misc), *dir(tkinter.Wm), *dir(tkinter.Pack), *dir(tkinter.Canvas), *dir(tkinter.Text), *dir(tkinter.Entry), *dir(ttk), "tkraft", "tk", "ttk", "tkinter", "root"} | {path.stem for path in SOURCE.glob("*.py")}


def unknown_names(module: str, text: str, sample: str) -> list[str]:
    """The names in backticks that neither the source nor the sample has."""
    found = []
    for code in re.findall(r"`([^`]+)`", text):
        dotted = re.fullmatch(r"([a-z_]\w*)\.(\w+)(\(.*\))?", code)
        if dotted and (SOURCE / f"{dotted[1]}.py").is_file() and definition(dotted[1], dotted[2]) is None and dotted[2] not in words_near(dotted[1]) or dotted and dotted[2][0].isupper() and not (SOURCE / f"{dotted[1]}.py").is_file() and dotted[1] not in ("tk", "ttk", "tkinter"):
            found.append(code)
        elif name := re.match(r"([A-Za-z_]\w+)(?=$|\(|=|\.)", code):
            if name[1] not in words_near(module) and name[1] not in re.findall(r"\w+", sample):
                found.append(code)
    return found


def surplus(module: str) -> list[str]:
    """What a text file describes though the source does not have it."""
    found = []
    for short, table in texts(module).items():
        if definition(module, short) is None:
            found.append(f"{module}.{short} is not in the source")
            continue
        whole = component(f"{module}.{short}")
        for part, items in (("options", whole.options), ("members", whole.members)):
            own = {item.name.lstrip("*") for item in items if item.owner == f"{module}.{short}"}
            found += [f"{module}.{short} has no {part[:-1]} {name}" for name in table.get(part, {}) if name not in own]
        found += [f"{module}.{short}: unknown table {key}" for key in table if key not in ("about", "guide", "sample", "parts", "options", "members")]
        words = [str(table.get(key, "")) for key in ("about", "guide")] + [str(text) for part in ("options", "members") for text in table.get(part, {}).values()]
        found += [f"{module}.{short}: do not write {hit.group(0)!r} in: {text[:70]}" for text in words if (hit := PLAIN.search(text))]
        found += [f"{module}.{short}: `{code}` is not a name in the source: {text[:70]}" for text in words for code in unknown_names(module, text, str(table.get("sample", "")))]
        if table.get("sample") and short not in table["sample"]:
            found.append(f"{module}.{short}: the sample does not use {short}")
    return found


if __name__ == "__main__":
    import build_site

    names = [name for name in build_site.entries() if not sys.argv[1:] or name.partition(".")[0] in sys.argv[1:]]
    lines = {line: None for name in names for line in missing(name)}
    lines |= {line: None for name in names for part in ("guide", "sample") if not text_for(name).get(part) for line in [f"{name} has no {part}"]}
    lines |= {line: None for module in {name.partition(".")[0] for name in names} for line in surplus(module)}
    print("\n".join(lines) or "complete")
    sys.exit(bool(lines))
