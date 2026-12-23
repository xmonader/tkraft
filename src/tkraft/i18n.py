"""Translator: gettext catalogs (.po or .mo), switching the language of open windows, and right to left layouts.

    self.translator.language_changed = self.on_language          # (translator, code)
    self.translator.set_language("de")                           # every open window is relabelled at once
    text = self.translator.tr("Saved")                           # text your own code shows
    text = self.translator.trn("%d file", "%d files", count) % count

Catalogs live in ``folder`` as ``<code>.po`` (plain text, edited by hand or with any .po editor) or
``<code>.mo`` (compiled), or in the classic ``<code>/LC_MESSAGES/<domain>.mo`` layout. A .po is compiled in
memory, so a translator needs no tools. ``fuzzy`` entries are not used. A catalog that cannot be read is
skipped and listed in ``problems``; the program then shows the original text. The language code is checked
(``de``, ``pt_BR``, ``zh-Hant``), so a code can never name a path.

What is translated: the ``text`` of labels, buttons and frames, window titles, menu entries, notebook tabs,
tree headings and tooltips. The original text of each one is remembered, so switching to another language
(or back to the original) always starts from the original. Text your code sets later is picked up the next
time the language changes (call ``tr`` where you set it to be right at once).

Right to left: for Arabic, Hebrew, Persian, Urdu and a few more, ``rtl="auto"`` mirrors every window: widgets
placed with ``place``, ``pack`` and ``grid`` swap sides, and the justification and anchor of texts flip. The
mirroring is reversible and is undone when you switch to a left to right language. A widget placed with an
anchor other than the top left corner is left where it is and listed in ``rtl_skipped``. After you open a window
in a right to left language, call ``apply(window)`` to translate and mirror it.
"""

from __future__ import annotations

import gettext
import io
import locale
import os
import re
import struct
import sys
import tkinter as tk
import weakref
from collections.abc import Callable
from tkinter import ttk
from typing import Any

from . import value as values

CODE = re.compile(r"[A-Za-z]{2,3}(?:[_-][A-Za-z0-9]{2,8}){0,2}")
RTL_LANGUAGES = frozenset({"ar", "he", "iw", "fa", "ur", "yi", "ps", "sd", "ug", "dv", "ckb", "ku"})
MAX_FILE = 8_000_000
RTL_MODES = ("auto", "on", "off")


class CatalogError(ValueError):
    """A catalog file cannot be used; the message says where and why."""


# -- the .po format -------------------------------------------------------------------------------------


def _unquote(text: str, where: str) -> str:
    text = text.strip()
    if len(text) < 2 or text[0] != '"' or text[-1] != '"':
        raise CatalogError(f"{where}: expected a quoted string, found {text[:30]!r}")
    out, body, index = [], text[1:-1], 0
    escapes = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "a": "\a", "b": "\b", "f": "\f", "v": "\v"}
    while index < len(body):
        char = body[index]
        if char == "\\":
            index += 1
            if index >= len(body):
                raise CatalogError(f"{where}: a string ends with a lone backslash")
            nxt = body[index]
            if nxt in escapes:
                out.append(escapes[nxt])
            elif nxt in "01234567":
                digits = nxt
                while len(digits) < 3 and index + 1 < len(body) and body[index + 1] in "01234567":
                    index += 1
                    digits += body[index]
                out.append(chr(int(digits, 8)))
            else:
                out.append("\\" + nxt)
        else:
            out.append(char)
        index += 1
    return "".join(out)


def parse_po(text: str, where: str = "catalog") -> list[dict[str, Any]]:
    """Entries of a .po text: dicts with ``msgctxt``, ``msgid``, ``msgid_plural``, ``msgstr`` (list), ``flags``, ``refs``, ``comments``."""
    entries: list[dict[str, Any]] = []
    entry: dict[str, Any] | None = None
    field: str | None = None
    index_of: int | None = None

    def fresh() -> dict[str, Any]:
        return {"msgctxt": None, "msgid": None, "msgid_plural": None, "msgstr": [], "flags": [], "refs": [], "comments": []}

    def finish() -> None:
        nonlocal entry
        if entry is not None and entry["msgid"] is None and entry["msgstr"]:
            raise CatalogError(f"{where}: a msgstr with no msgid before it")
        if entry is not None and entry["msgid"] is not None:
            entries.append(entry)
        entry = None

    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        here = f"{where}:{number}"
        if not line:
            finish()
            field = None
            continue
        if line.startswith("#~"):
            continue  # an obsolete entry
        if line.startswith("#"):
            if entry is not None and entry["msgid"] is not None:
                finish()  # a comment after the strings of an entry begins the next one
            entry = entry or fresh()
            if line.startswith("#,"):
                entry["flags"] += [flag.strip() for flag in line[2:].split(",") if flag.strip()]
            elif line.startswith("#:"):
                entry["refs"] += line[2:].split()
            elif line.startswith("#."):
                entry["comments"].append(line[2:].strip())
            continue
        entry = entry or fresh()
        match = re.match(r"(msgctxt|msgid_plural|msgid|msgstr(?:\[(\d+)\])?)\s*(\".*)$", line)
        if match:
            keyword, plural_index, rest = match.group(1), match.group(2), match.group(3)
            value = _unquote(rest, here)
            if keyword == "msgctxt":
                if entry["msgid"] is not None:
                    finish()
                    entry = fresh()
                entry["msgctxt"], field = value, "msgctxt"
            elif keyword == "msgid":
                if entry["msgid"] is not None:
                    finish()
                    entry = fresh()
                entry["msgid"], field = value, "msgid"
            elif keyword == "msgid_plural":
                entry["msgid_plural"], field = value, "msgid_plural"
            else:
                position = int(plural_index) if plural_index is not None else 0
                if position > 20:
                    raise CatalogError(f"{here}: more than 21 plural forms")
                while len(entry["msgstr"]) <= position:
                    entry["msgstr"].append("")
                entry["msgstr"][position] = value
                field, index_of = "msgstr", position
            continue
        if line.startswith('"'):
            value = _unquote(line, here)
            if field in ("msgctxt", "msgid", "msgid_plural"):
                entry[field] = (entry[field] or "") + value
            elif field == "msgstr" and index_of is not None:
                entry["msgstr"][index_of] += value
            else:
                raise CatalogError(f"{here}: a string with no key before it")
            continue
        raise CatalogError(f"{here}: cannot read this line: {line[:40]!r}")
    finish()
    return entries


def _quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r") + '"'


def _emit(keyword: str, text: str) -> list[str]:
    if "\n" in text[:-1]:
        parts = text.split("\n")
        pieces = [part + "\n" for part in parts[:-1]] + ([parts[-1]] if parts[-1] else [])
        return [f"{keyword} \"\""] + [_quote(piece) for piece in pieces]
    return [f"{keyword} {_quote(text)}"]


def write_po(entries: list[dict[str, Any]]) -> str:
    """The text of a .po file for entries as ``parse_po`` returns them (the header entry first)."""
    blocks = []
    for entry in entries:
        lines = [f"#. {c}" for c in entry.get("comments", [])]
        references = entry.get("refs", [])
        for start in range(0, len(references), 4):
            lines.append("#: " + " ".join(references[start:start + 4]))
        if entry.get("flags"):
            lines.append("#, " + ", ".join(entry["flags"]))
        if entry.get("msgctxt") is not None:
            lines += _emit("msgctxt", entry["msgctxt"])
        lines += _emit("msgid", entry["msgid"])
        if entry.get("msgid_plural") is not None:
            lines += _emit("msgid_plural", entry["msgid_plural"])
            forms = entry["msgstr"] or ["", ""]
            for number, form in enumerate(forms):
                lines += _emit(f"msgstr[{number}]", form)
        else:
            lines += _emit("msgstr", (entry["msgstr"] or [""])[0])
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def _utf8_header(header: str) -> str:
    """The header with the charset the compiled file has, whatever the .po file said (xgettext writes ``CHARSET``)."""
    lines = [line for line in header.split("\n") if line and not line.lower().startswith("content-type:")]
    return "\n".join(["Content-Type: text/plain; charset=UTF-8", *lines]) + "\n"


def compile_mo(entries: list[dict[str, Any]]) -> bytes:
    """A GNU .mo file for the usable entries (translated, not fuzzy; the header always), in UTF-8."""
    table: dict[bytes, bytes] = {}
    for entry in entries:
        forms = entry["msgstr"]
        if entry["msgid"] != "" and ("fuzzy" in entry["flags"] or not any(forms)):
            continue
        key = entry["msgid"]
        if entry["msgctxt"] is not None:
            key = entry["msgctxt"] + "\x04" + key
        value = "\x00".join(forms)
        if entry["msgid_plural"] is not None:
            key = key + "\x00" + entry["msgid_plural"]
        if entry["msgid"] == "" and entry["msgctxt"] is None:
            value = forms[0] if forms else ""
        table[key.encode("utf-8")] = value.encode("utf-8")
    if table:
        table[b""] = _utf8_header(table.get(b"", b"").decode("utf-8")).encode("utf-8")
    keys = sorted(table)
    count = len(keys)
    header = 7 * 4
    originals_at = header
    translations_at = originals_at + count * 8
    data_at = translations_at + count * 8
    ids, strs = b"", b""
    id_table, str_table = [], []
    for key in keys:
        id_table.append((len(key), data_at + len(ids)))
        ids += key + b"\x00"
    base = data_at + len(ids)
    for key in keys:
        str_table.append((len(table[key]), base + len(strs)))
        strs += table[key] + b"\x00"
    out = struct.pack("<7I", 0x950412DE, 0, count, originals_at, translations_at, 0, 0)
    out += b"".join(struct.pack("<II", *pair) for pair in id_table)
    out += b"".join(struct.pack("<II", *pair) for pair in str_table)
    return out + ids + strs


def read_catalog(path: str) -> gettext.GNUTranslations:
    """The catalog in a .po or .mo file; CatalogError when it cannot be used."""
    try:
        if os.path.getsize(path) > MAX_FILE:
            raise CatalogError(f"{path}: the file is too large")
        with open(path, "rb") as stream:
            raw = stream.read()
    except OSError as error:
        raise CatalogError(f"{path}: {error.strerror or error}") from None
    try:
        if path.endswith(".po"):
            raw = compile_mo(parse_po(raw.decode("utf-8-sig"), os.path.basename(path)))
        return gettext.GNUTranslations(io.BytesIO(raw))
    except (OSError, UnicodeDecodeError, ValueError, struct.error, SyntaxError, RecursionError, LookupError) as error:
        raise CatalogError(f"{path}: {error}") from None


def plural_error(catalog: gettext.NullTranslations) -> str:
    """Why the catalog's Plural-Forms rule cannot be used ("" when it can). A rule such as ``n % 0`` raises
    on every call, and Python's gettext evaluates it even for a plain ``gettext``."""
    rule = getattr(catalog, "plural", None)
    if rule is None:
        return ""
    try:
        for count in (0, 1, 2, 3, 4, 5, 10, 11, 12, 21, 100, 101, 1000):
            rule(count)
    except (ArithmeticError, RecursionError, ValueError, TypeError) as error:
        return f"the Plural-Forms rule fails ({type(error).__name__}: {error})"
    return ""


# -- the component --------------------------------------------------------------------------------------


def system_languages() -> list[str]:
    """The user's languages, most wanted first (``de_DE`` gives ``de_DE`` then ``de``)."""
    found: list[str] = []
    for variable in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        for part in os.environ.get(variable, "").split(":"):
            found.append(part)
    try:
        found.append(locale.getlocale()[0] or "")
    except (ValueError, TypeError):
        pass
    result: list[str] = []
    for item in found:
        item = item.split(".")[0].split("@")[0].strip()
        if CODE.fullmatch(item) and item not in result:
            result.append(item)
            short = re.split(r"[_-]", item)[0]
            if short not in result:
                result.append(short)
    return result


def is_rtl(code: str) -> bool:
    return bool(code) and re.split(r"[_-]", code)[0].lower() in RTL_LANGUAGES


class Translator:
    language_changed: Callable[..., Any] | None = None    # (translator, code)

    def __init__(self, master: tk.Misc, name: str = "", folder: str = "locale", domain: str = "app", language: str = "",
                 rtl: str = "auto", base_dir: str = "") -> None:
        if rtl not in RTL_MODES:
            raise ValueError(f"Translator rtl must be one of {', '.join(RTL_MODES)}: {rtl!r}")
        if language and not CODE.fullmatch(language):
            raise ValueError(f"Translator language is a code such as 'de' or 'pt_BR': {language!r}")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,60}", domain):
            raise ValueError(f"Translator domain is a plain name: {domain!r}")
        self.master, self.name = master, name
        self.window = master.winfo_toplevel()
        self.folder, self.domain, self.rtl, self.base_dir = str(folder), domain, rtl, str(base_dir)
        self.problems: list[str] = []
        self._plural_broken = False
        self.rtl_skipped: list[str] = []
        self._catalog: gettext.NullTranslations = gettext.NullTranslations()
        self._language = ""
        self._seen: weakref.WeakKeyDictionary[Any, dict[str, tuple[str, str]]] = weakref.WeakKeyDictionary()
        self._mirrored: weakref.WeakKeyDictionary[Any, dict[str, Any]] = weakref.WeakKeyDictionary()
        self._columns: dict[Any, dict[str, Any]] = {}
        self._flipped: weakref.WeakKeyDictionary[Any, dict[str, str]] = weakref.WeakKeyDictionary()
        self._direction = False
        self._start = language
        self.window.bind("<Destroy>", self._gone, add="+")

    # -- languages ---------------------------------------------------------------------------------

    @property
    def language(self) -> str:
        return self._language

    @property
    def is_rtl(self) -> bool:
        return self._direction

    def _root(self) -> str:
        folder = self.folder
        return folder if os.path.isabs(folder) or not self.base_dir else os.path.join(self.base_dir, folder)

    def _file_for(self, code: str) -> str | None:
        root = os.path.realpath(self._root())
        for path in (f"{code}.mo", f"{code}.po", os.path.join(code, "LC_MESSAGES", f"{self.domain}.mo"),
                     os.path.join(code, "LC_MESSAGES", f"{self.domain}.po")):
            full = os.path.realpath(os.path.join(root, path))
            if os.path.isfile(full) and os.path.commonpath([root, full]) == root:
                return full
        return None

    def available(self) -> list[str]:
        """The language codes that have a catalog in the folder."""
        root = self._root()
        found: set[str] = set()
        try:
            names = os.listdir(root)
        except OSError:
            return []
        for name in names:
            stem = name.rsplit(".", 1)[0] if name.endswith((".po", ".mo")) else name
            if CODE.fullmatch(stem) and self._file_for(stem):
                found.add(stem)
        return sorted(found)

    def set_language(self, code: str = "") -> str:
        """Switch to ``code`` (``""`` follows the system, ``"en"`` or an unknown code shows the original text).
        Every open window is relabelled; the language that is in use is returned."""
        if code and not CODE.fullmatch(code):
            raise ValueError(f"Not a language code: {code!r}")
        wanted = [code] if code else system_languages()
        catalog: gettext.NullTranslations = gettext.NullTranslations()
        chosen = ""
        broken = False
        for candidate in wanted:
            for variant in dict.fromkeys([candidate, re.split(r"[_-]", candidate)[0]]):
                path = self._file_for(variant) or self._file_for(variant.replace("-", "_"))
                if path is None:
                    continue
                try:
                    catalog = read_catalog(path)
                except CatalogError as error:
                    self.problems.append(str(error))
                    print(f"translator: {error}", file=sys.stderr)
                    continue
                reason = plural_error(catalog)
                if reason:
                    # keep the translated texts, but never evaluate the rule: plurals show the source text
                    message = f"{path}: {reason}; plural texts are shown untranslated"
                    if message not in self.problems:
                        self.problems.append(message)
                        print(f"translator: {message}", file=sys.stderr)
                    catalog.plural = lambda n: 0 if n == 1 else 1  # type: ignore[method-assign]
                    broken = True
                chosen = variant
                break
            if chosen:
                break
        self._catalog = catalog
        self._plural_broken = broken
        self._language = chosen or (code or "")
        self.apply()
        if self.language_changed is not None:
            try:
                self.language_changed(self, self._language)
            except Exception:  # noqa: BLE001
                values.report_error(self.window)
        return self._language

    def start(self) -> str:
        """Choose the first language (the ``language`` property, or the system's) and relabel the windows."""
        return self.set_language(self._start)

    # -- translating ----------------------------------------------------------------------------------

    def tr(self, text: str, context: str = "") -> str:
        """The translation of ``text`` (the text itself when there is none)."""
        if not text:
            return text
        if context:
            found = self._catalog.pgettext(context, text)
            return found
        return self._catalog.gettext(text)

    __call__ = tr

    def trn(self, singular: str, plural: str, count: int) -> str:
        """The form for ``count`` (use ``% count`` on the result)."""
        if self._plural_broken:
            return singular if count == 1 else plural
        return self._catalog.ngettext(singular, plural, count)

    # -- relabelling open windows ------------------------------------------------------------------------------

    def _slot(self, widget: Any, key: str, current: str) -> str:
        """The original text for ``key`` of ``widget``, given what it shows now."""
        slots = self._seen.setdefault(widget, {})
        known = slots.get(key)
        original = known[0] if known is not None and current == known[1] else current
        return original

    def _set(self, widget: Any, key: str, original: str, shown: str) -> None:
        self._seen.setdefault(widget, {})[key] = (original, shown)

    def apply(self, root: tk.Misc | None = None) -> None:
        """Translate (or restore) every text under ``root`` (default: all windows of the program) and set the direction."""
        start = root if root is not None else self.window
        wanted_rtl = self.rtl == "on" or (self.rtl == "auto" and is_rtl(self._language))
        for widget in self._walk(start):
            try:
                self._relabel(widget)
            except tk.TclError:
                continue  # destroyed while we walked
        self._set_direction(start, wanted_rtl)

    def _walk(self, widget: tk.Misc) -> list[tk.Misc]:
        found = [widget]
        try:
            children = widget.winfo_children()
        except tk.TclError:
            return found
        for child in children:
            found += self._walk(child)
        return found

    def _relabel(self, widget: Any) -> None:
        if isinstance(widget, tk.Menu):
            self._relabel_menu(widget)
            return
        if isinstance(widget, (tk.Toplevel, tk.Tk)):
            self._text(widget, "title", lambda: widget.title(), lambda value: widget.title(value))
        if isinstance(widget, ttk.Notebook):
            for tab in widget.tabs():
                self._text(widget, f"tab:{tab}", lambda t=tab: widget.tab(t, "text"), lambda value, t=tab: widget.tab(t, text=value))
        if isinstance(widget, ttk.Treeview):
            for column in ("#0", *widget.cget("columns")):
                self._text(widget, f"heading:{column}", lambda c=column: widget.heading(c, "text"),
                           lambda value, c=column: widget.heading(c, text=value))
        tooltip = getattr(widget, "_tkrad_tooltip", None)
        if tooltip is not None and isinstance(getattr(tooltip, "_text", None), str):
            self._text(widget, "tooltip", lambda: tooltip._text, lambda value: tooltip.set_text(value))
        if "text" in widget.keys() and not isinstance(widget, (tk.Text, ttk.Treeview, ttk.Entry, tk.Entry)):
            self._text(widget, "text", lambda: str(widget.cget("text")), lambda value: widget.configure(text=value))

    def _relabel_menu(self, menu: tk.Menu) -> None:
        try:
            last = menu.index("end")
        except tk.TclError:
            return
        if last is None:
            return
        # Entries are remembered by position, and the program may have inserted or removed some since.
        moved = {shown: original for key, (original, shown) in self._seen.get(menu, {}).items() if key.startswith("entry:")}
        for index in range(last + 1):
            if menu.type(index) in ("separator", "tearoff"):
                continue
            key, label = f"entry:{index}", str(menu.entrycget(index, "label"))
            known = self._seen.get(menu, {}).get(key)
            if label in moved and (known is None or known[1] != label):
                self._set(menu, key, moved[label], label)
            self._text(menu, key, lambda text=label: text, lambda value, i=index: self._put_label(menu, i, value))

    @staticmethod
    def _put_label(menu: tk.Menu, index: int, value: str) -> None:
        try:
            underline = int(menu.entrycget(index, "underline"))
        except (tk.TclError, ValueError):
            underline = -1
        # a mnemonic position belongs to the original text; keep it only where the new text still has that letter
        menu.entryconfigure(index, label=value, underline=underline if 0 <= underline < len(value) else -1)

    def _text(self, widget: Any, key: str, get: Callable[[], str], put: Callable[[str], None]) -> None:
        current = get()
        if not current:
            return
        original = self._slot(widget, key, current)
        shown = self.tr(original)
        if shown != current:
            put(shown)
        self._set(widget, key, original, shown)

    # -- direction -------------------------------------------------------------------------------------------

    def _set_direction(self, start: tk.Misc, rtl: bool) -> None:
        if not rtl and not self._direction:
            return
        if not self._direction or not rtl:
            self.rtl_skipped = []
        if rtl:
            for widget in self._walk(start):
                # Windows opened since the last switch still have to be mirrored, the others only once.
                if widget not in self._mirrored and widget not in self._flipped:
                    self._mirror(widget)
        else:
            for widget in self._walk(start):
                self._restore(widget)
        self._direction = rtl

    _SWAP = {"w": "e", "e": "w", "nw": "ne", "ne": "nw", "sw": "se", "se": "sw", "left": "right", "right": "left"}

    def _mirror(self, widget: Any) -> None:
        manager = widget.winfo_manager()
        saved: dict[str, Any] = {}
        if manager == "place":
            info = {k: v for k, v in widget.place_info().items() if v not in ("", None) and k != "in"}
            saved = {"manager": "place", "info": info}
            if info.get("anchor", "nw") != "nw":
                self._skip(widget)
                saved = {}
            else:
                relx, relwidth = float(info.get("relx", 0)), float(info.get("relwidth", 0))
                width = int(float(info["width"])) if "width" in info else (0 if relwidth else widget.winfo_reqwidth())
                x = int(float(info.get("x", 0)))
                widget.place_configure(relx=1 - relx - relwidth, x=-(x + width), **({} if "width" in info or relwidth else {"width": width}))
        elif manager == "pack":
            info = {k: v for k, v in widget.pack_info().items() if k != "in"}
            saved = {"manager": "pack", "info": info}
            changes: dict[str, Any] = {}
            if info.get("side") in ("left", "right"):
                changes["side"] = self._SWAP[info["side"]]
            if info.get("anchor") in self._SWAP:
                changes["anchor"] = self._SWAP[info["anchor"]]
            padx = info.get("padx")
            if isinstance(padx, (tuple, list)) and len(padx) == 2:
                changes["padx"] = (padx[1], padx[0])
            if changes:
                widget.pack_configure(**changes)
        elif manager == "grid":
            info = {k: v for k, v in widget.grid_info().items() if k != "in"}
            saved = {"manager": "grid", "info": info}
            parent = widget.master
            if parent not in self._columns:
                columns = [int(c.grid_info()["column"]) + int(c.grid_info().get("columnspan", 1)) - 1 for c in parent.grid_slaves()]
                last = max(columns) if columns else 0
                weights = {c: int(parent.grid_columnconfigure(c, "weight")) for c in range(last + 1)}
                self._columns[parent] = {"last": last, "weights": weights}
                for column, weight in weights.items():
                    parent.grid_columnconfigure(last - column, weight=weight)
            last = self._columns[parent]["last"]
            first = int(info["column"])
            span = int(info.get("columnspan", 1))
            if first + span - 1 > last:  # added to a mirrored grid later, beyond its old last column
                self._skip(widget)
                return
            changes = {"column": last - (first + span - 1)}
            sticky = str(info.get("sticky", ""))
            if sticky:
                changes["sticky"] = "".join(self._SWAP.get(ch, ch) for ch in sticky)
            padx = info.get("padx")
            if isinstance(padx, (tuple, list)) and len(padx) == 2:
                changes["padx"] = (padx[1], padx[0])
            widget.grid_configure(**changes)
        if saved:
            self._mirrored[widget] = saved
        flips: dict[str, str] = {}
        for option in ("justify", "anchor"):
            if option in widget.keys():
                value = str(widget.cget(option))
                swapped = self._SWAP.get(value)
                if swapped and not (option == "anchor" and manager == "pack"):
                    flips[option] = value
                    widget.configure(**{option: swapped})
        if flips:
            self._flipped[widget] = flips

    def _skip(self, widget: Any) -> None:
        if str(widget) not in self.rtl_skipped:
            self.rtl_skipped.append(str(widget))

    def _restore(self, widget: Any) -> None:
        saved = self._mirrored.pop(widget, None)
        if saved:
            if saved["manager"] == "place":
                widget.place_configure(**saved["info"])
            elif saved["manager"] == "pack":
                widget.pack_configure(**saved["info"])
            elif saved["manager"] == "grid":
                widget.grid_configure(**saved["info"])
        for option, value in self._flipped.pop(widget, {}).items():
            widget.configure(**{option: value})
        grid = self._columns.pop(widget, None)
        if grid:
            for column, weight in grid["weights"].items():
                widget.grid_columnconfigure(column, weight=weight)

    def _gone(self, event: Any) -> None:
        if event.widget is self.window:
            self._seen = weakref.WeakKeyDictionary()
            self._mirrored = weakref.WeakKeyDictionary()
            self._columns.clear()


__all__ = ["CODE", "CatalogError", "Translator", "compile_mo", "is_rtl", "parse_po", "read_catalog", "system_languages", "write_po"]
