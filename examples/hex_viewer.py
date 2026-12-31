"""A read-only hex viewer: open any file, scroll its bytes, change the row width and search for text or bytes.

    python examples/hex_viewer.py [file]    # without one this program's own source is shown
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import ttk

from tkraft import buttons, dialogs, fields, hexview, press, theme, toast, toggles, window
from tkraft.navigation import MenuItem

ROW_WIDTHS = ("8", "16", "32")


def parse_search(text: str, as_hex: bool) -> bytes:
    """The bytes to find: UTF-8 text, or hex digits with spaces, ``0x`` allowed before a group."""
    if not text.strip():
        raise ValueError("Type something to find.")
    if not as_hex:
        return text.encode("utf-8")
    digits = []
    for token in text.split():
        if token[:2].lower() == "0x":
            token = token[2:]
        digits.append(token)
    joined = "".join(digits)
    if not joined or any(char not in "0123456789abcdefABCDEF" for char in joined):
        raise ValueError("Hex bytes use the digits 0-9 and a-f only.")
    if len(joined) % 2:
        raise ValueError("Hex bytes need an even number of digits: two for each byte.")
    return bytes.fromhex(joined)


def size_text(size: int) -> str:
    return f"{size:,} bytes (0x{size:X})"


class HexViewer:
    """The window: a read-only HexEditor, a find bar and the offset of the caret."""

    def __init__(self, root: tk.Tk, path: Path | None = None) -> None:
        self.root = root
        self.file: object | None = None  # the open binary file that the editor reads from
        self.path: Path | None = None
        px = theme.attach(root, {"mode": "system"}).px
        self.app = window.AppWindow(root, "Hex viewer", size=(1120, 700), min_size=(740, 460))
        self.app.menu_bar.add_menu("&File", [
            MenuItem("Open file", self.choose_file, icon="folder", shortcut="Ctrl+O"), "-", MenuItem("Quit", self.app.close, shortcut="Ctrl+Q"),
        ])
        self.app.toolbar.add_button("folder", "Open", self.choose_file)
        self.where = self.app.status_bar.add_panel("No file open", width="stretch")
        self.size_panel = self.app.status_bar.add_panel("", width=180)
        self.caret_panel = self.app.status_bar.add_panel("Offset 0x00000000", width=170)
        self.toast = toast.Toast(root, margin=48)

        pad = px(12)
        body = ttk.Frame(self.app.body, padding=(pad, pad, pad, pad))
        body.pack(fill="both", expand=True)
        bar = ttk.Frame(body)
        bar.pack(fill="x", pady=(0, px(4)))
        ttk.Label(bar, text="Find", style="Muted.TLabel").pack(side="left", padx=(0, px(8)))
        self.needle = fields.LabeledEntry(bar, placeholder="Text, or hex bytes with 0x or spaces", icon="search", width=34)
        self.needle.pack(side="left")
        self.needle.entry.bind("<Return>", lambda _event: self.find_next())
        self.hex_box = toggles.Checkbox(bar, "Hex bytes", False)
        self.hex_box.pack(side="left", padx=(px(8), px(8)))
        press.Button(bar, "Find", self.find_next, kind="accent", icon="search").pack(side="left")
        self.row_group = buttons.ButtonGroup(bar, items=ROW_WIDTHS, mode="single", value="16")
        self.row_group.pack(side="right")
        self.row_group.on_change = lambda value: self.set_row_width(value)
        ttk.Label(bar, text="Bytes per row", style="Muted.TLabel").pack(side="right", padx=(0, px(8)))
        self.message = ttk.Label(body, text="", style="Muted.TLabel")
        self.message.pack(fill="x", pady=(0, px(6)))

        self.editor = hexview.HexEditor(body, data=b"", read_only=True, bytes_per_row=16)
        self.editor.pack(fill="both", expand=True)
        self.editor.bind("<<CaretMoved>>", self._caret_moved, add="+")
        root.bind("<Destroy>", self._root_destroyed, add="+")
        if path is not None:
            self.open_file(path)

    # -- files --------------------------------------------------------------------------------------

    def choose_file(self) -> None:
        chosen = dialogs.OpenDialog(self.root, "Open a file to view", ("All files|*.*",)).execute()
        if chosen:
            self.open_file(Path(chosen))

    def open_file(self, path: Path) -> bool:
        """Show a file read-only. A file that cannot be read leaves the one already open as it was."""
        path = Path(path)
        try:
            handle = path.open("rb")
        except OSError as error:
            self._failed(f"Cannot open {path.name}: {error}")
            return False
        try:
            self.editor.set_data(handle)
        except (OSError, ValueError, TypeError) as error:
            handle.close()
            self._restore()
            self._failed(f"Cannot read {path.name}: {error}")
            return False
        old = self.file
        self.file, self.path = handle, path
        if old is not None:
            old.close()  # type: ignore[attr-defined]
        self.app.title = f"{path.name} - Hex viewer"
        self.where.text = str(path)
        self.size_panel.text = size_text(self.editor.length)
        self.message.configure(text="")
        self.needle.invalid = False
        self._show_caret()
        return True

    def _restore(self) -> None:
        """After a file failed to open, put the previous one back in the editor."""
        if self.file is not None:
            try:
                self.editor.set_data(self.file)
                return
            except (OSError, ValueError, TypeError):
                self.file.close()  # type: ignore[attr-defined]
                self.file = self.path = None
                self.where.text = "No file open"
                self.size_panel.text = ""
                self.caret_panel.text = "Offset 0x00000000"
        self.editor.set_data(b"")

    def _failed(self, text: str) -> None:
        self.message.configure(text=text)
        self.toast.show(text, kind="error")

    # -- searching and widths ------------------------------------------------------------------------

    def find_next(self) -> int | None:
        """Find the next place of what the search field holds; returns its offset or None."""
        if self.path is None:
            self._failed("Open a file first.")
            return None
        try:
            needle = parse_search(self.needle.value, bool(self.hex_box.value))
        except ValueError as error:
            self.needle.invalid = True
            self.message.configure(text=str(error))
            return None
        self.needle.invalid = False
        found = self.editor.find(needle)
        if found is None:
            self.message.configure(text=f"Not found: {self.needle.value}")
        else:
            self.message.configure(text=f"Found at 0x{found:08X} ({found:,})")
            self._show_caret()
        return found

    def set_row_width(self, width: int | str) -> bool:
        """Show 8, 16 or 32 bytes in each row."""
        try:
            number = int(width)
        except (TypeError, ValueError):
            return False
        if number not in (8, 16, 32):
            return False
        self.editor.bytes_per_row = number
        return True

    # -- the caret ------------------------------------------------------------------------------------

    def _caret_moved(self, _event: tk.Event) -> None:
        self._show_caret()

    def _show_caret(self) -> None:
        selected = self.editor.selection
        offset = self.editor.caret
        text = f"Offset 0x{offset:08X}"
        if selected is not None:
            text += f"  ({selected[1] - selected[0]} selected)"
        self.caret_panel.text = text

    def _root_destroyed(self, event: tk.Event) -> None:
        if event.widget is self.root and self.file is not None:
            self.file.close()  # type: ignore[attr-defined]
            self.file = None


def main() -> None:
    if len(sys.argv) > 1:
        path = Path(sys.argv[1]).resolve()
        if not path.exists():
            sys.exit(f"{path} does not exist")
    else:
        path = Path(__file__).resolve()
    root = tk.Tk()
    root.viewer = HexViewer(root, path)  # type: ignore[attr-defined]  # for scripts that drive the window
    root.mainloop()


if __name__ == "__main__":
    main()
