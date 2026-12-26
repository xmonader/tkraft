"""Large icons with captions that wrap to the width of the view. Standard library only.

``TileView`` shows ``items`` (``{"text": caption, "image": path}``), or the rows of a model (a caption
column and an image column), as tiles in rows. The tiles flow to the width of the widget and a
scroll bar appears when they do not all fit. Only the tiles in view are drawn, so a list of
100,000 pictures is as quick as one of ten, and a picture is loaded when its tile first shows.

The tile under the pointer is shaded and a selected one has a ring in the accent colour. With ``shadow`` each
tile is a raised card. A tile without a picture shows a grey icon in its place.

Click selects (Ctrl toggles and Shift extends with ``selectmode="extended"``). Arrow keys move over
the tiles, Home and End go to the first and last, Page Up and Page Down move a screenful, Enter or a
double click activates, Space toggles in extended mode, Ctrl+A selects all.

Images: a path goes to ``loader(path)`` (a generated form passes its own, which finds the file next to
the program and scales it on a high-DPI screen); ``image:<list>/<name>`` is looked up in ``lists``, a
dict of the form's image lists. A picture bigger than ``icon_size`` is shrunk by a whole factor.
"""

from __future__ import annotations

import math
import tkinter as tk
from collections.abc import Callable, Iterable
from tkinter import font as tkfont
from tkinter import ttk
from typing import Any

from . import cells as cells
from . import icons as icons
from . import look as look
from . import model as models
from . import paint as paint

SELECT_MODES = ("browse", "extended", "none")
IMAGE_PREFIX = "image:"
CAPTION_LINES = 2
PICTURE_CACHE = 600
WHEEL_STEP = 40


def _fitting(font: tkfont.Font, word: str, width: int) -> int:
    """How many characters of ``word`` fit in ``width`` pixels (at least one), in few measurements."""
    low, high = 1, 2
    while high < len(word) and font.measure(word[:high]) <= width:
        low, high = high, high * 2
    high = min(high, len(word))
    while low < high:
        middle = (low + high + 1) // 2
        if font.measure(word[:middle]) <= width:
            low = middle
        else:
            high = middle - 1
    return low


def _break(font: tkfont.Font, text: str, width: int, limit: int) -> list[str]:
    """The first ``limit`` lines of ``text`` broken at spaces to ``width`` pixels (a word wider than that is cut)."""
    lines: list[str] = []
    current = ""
    for word in text.split():
        while len(lines) < limit and word and font.measure(word) > width:
            if current:
                lines.append(current)
                current = ""
            cut = _fitting(font, word, width)
            lines.append(word[:cut])
            word = word[cut:]
        if len(lines) >= limit:
            return lines[:limit]
        if not word:
            continue
        trial = f"{current} {word}".strip()
        if font.measure(trial) <= width:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def wrap_caption(font: tkfont.Font, text: str, width: int, lines: int = CAPTION_LINES) -> str:
    """``text`` in at most ``lines`` lines of ``width`` pixels; what does not fit ends the last line with an ellipsis."""
    parts = _break(font, text, width, lines + 1)  # one line more than fits says that there is more
    if len(parts) <= lines:
        return "\n".join(parts)
    kept = parts[:lines]
    last = " ".join([kept[-1], *parts[lines:]])
    while last and font.measure(last + "\u2026") > width:
        last = last[:-1]
    kept[-1] = last + "\u2026"
    return "\n".join(kept)


class TileView(look.Watchable, models.ModelClient, cells.Panel):
    """Tiles of an icon over a caption."""

    empty_text = "No items"

    def __init__(
        self,
        master: tk.Misc,
        items: Iterable[Any] = (),
        model: Any = None,
        caption: str = "",
        image: str = "",
        tile_width: int = 112,
        icon_size: int = 48,
        selectmode: str = "browse",
        loader: Callable[[str], tk.PhotoImage] | None = None,
        lists: dict[str, Any] | None = None,
        state: str = "normal",
        shadow: bool = False,
        **options: Any,
    ) -> None:
        super().__init__(master, borderwidth=0, highlightthickness=0)
        self._init_panel(options.get("background") or "", outlined=not shadow)
        self.shadow = bool(shadow)
        for name in ("background", "foreground", "font"):
            options.pop(name, None)
        if options:
            raise TypeError(f"TileView does not take {', '.join(sorted(options))}")
        if selectmode not in SELECT_MODES:
            raise ValueError(f"selectmode must be one of {', '.join(SELECT_MODES)}, not {selectmode!r}")
        for name, number, low, high in (("tile_width", tile_width, 32, 600), ("icon_size", icon_size, 8, 256)):
            if not isinstance(number, int) or isinstance(number, bool) or not low <= number <= high:
                raise ValueError(f"{name} must be a whole number from {low} to {high}")
        self._init_watch()
        self.caption_key, self.image_key = caption, image
        self.selectmode = selectmode
        self._tile_w = tile_width
        self._icon = icon_size
        self._loader = loader
        self._lists = lists or {}
        self._state = state if state in {"normal", "disabled"} else "normal"
        self._items: list[dict[str, str]] = []
        self._pictures: dict[int, tk.PhotoImage | None] = {}
        self._selected: set[int] = set()
        self._cursor = -1
        self._anchor = -1
        self._top = 0
        self._cols = 1
        self._pitch = 0  # the width of a column
        self._hovered = -1
        self._shown: list[tk.PhotoImage] = []  # the boxes on the canvas: Tk blanks an image nobody holds
        self._captions: dict[tuple[str, int], str] = {}
        self._font = tkfont.Font(font="TkDefaultFont")
        # Never shown. Tk drops a font nothing uses, and then loads it again for every measurement of a redraw.
        self._font_user = tk.Label(self, font=self._font)
        self.on_select: Callable[[list[int]], Any] | None = None
        self.on_activate: Callable[[int], Any] | None = None
        edge, cap = look.px(self, cells.EDGE), look.px(self, cells.CAP)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.canvas = self.body = tk.Canvas(self, highlightthickness=0, borderwidth=0, takefocus=True)
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self._yview)
        self.canvas.grid(row=0, column=0, sticky="nsew", padx=(edge, 0), pady=cap)
        self.vbar.grid(row=0, column=1, sticky="ns", pady=cap)
        self.columnconfigure(2, minsize=edge)
        self.vbar.grid_remove()
        for sequence, handler in (
            ("<Configure>", lambda _e: self._layout()), ("<Button-1>", self._press), ("<Double-Button-1>", self._double),
            ("<Key>", self._key), ("<MouseWheel>", self._wheel), ("<Button-4>", self._wheel), ("<Button-5>", self._wheel),
            ("<FocusIn>", lambda _e: self._draw()), ("<FocusOut>", lambda _e: self._draw()),
            ("<Motion>", lambda event: self._hover(self._index_at(event.x, event.y))), ("<Leave>", lambda _e: self._hover(None)),
        ):
            self.canvas.bind(sequence, handler)
        if not self.shadow:
            self._watch_focus(self.canvas)
        look.follow(self, self._restyle)
        if model is not None:
            self.model = model
        else:
            self.items = list(items)
        self._restyle()
        if self._state == "disabled":
            self.set_enabled(False)

    # -- items
    @property
    def items(self) -> list[dict[str, str]]:
        return [dict(item) for item in self._items]

    @items.setter
    def items(self, items: Iterable[Any]) -> None:
        made: list[dict[str, str]] = []
        for item in items:
            if isinstance(item, str):
                item = {"text": item}
            if not isinstance(item, dict):
                raise TypeError("A tile is a caption or a dict with text and image")
            made.append({"text": str(item.get("text", "")), "image": str(item.get("image", "") or "")})
        self._items = made
        self._pictures.clear()
        self._selected.clear()
        self._cursor = self._anchor = -1
        self._top = 0
        self._layout()
        self._announce()

    def _model_changed(self, change: models.Change) -> None:
        source = self.model
        if source is None:
            self.items = []
            return
        caption = self.caption_key or next((c.key for c in source.columns if c.type == "text"), models.first_key(source))
        if not caption:  # a model without columns has no tiles
            self.items = []
            return
        picture = self.image_key if self.image_key in source.keys else ""
        count = source.count()
        expected = len(self._items) + (change.count if change.kind == "insert" else -change.count if change.kind == "remove" else 0)
        if change.kind == "reset" or expected != count:
            self._items = [self._row_item(source, i, caption, picture) for i in range(count)]
            self._pictures.clear()
            self._selected.clear()
            self._cursor = self._anchor = -1
            self._top = 0
        elif change.kind == "insert":
            at, amount = change.index, change.count
            self._items[at:at] = [self._row_item(source, at + n, caption, picture) for n in range(amount)]
            self._pictures = {(i + amount if i >= at else i): pic for i, pic in self._pictures.items()}
            self._selected = {i + amount if i >= at else i for i in self._selected}
            for name in ("_cursor", "_anchor"):
                spot = getattr(self, name)
                setattr(self, name, spot + amount if spot >= at else spot)
        elif change.kind == "remove":
            at, amount = change.index, change.count
            del self._items[at:at + amount]
            self._pictures = {(i - amount if i >= at + amount else i): pic for i, pic in self._pictures.items() if not at <= i < at + amount}
            self._selected = {i - amount if i >= at + amount else i for i in self._selected if not at <= i < at + amount}
            for name in ("_cursor", "_anchor"):
                spot = getattr(self, name)
                setattr(self, name, -1 if at <= spot < at + amount else spot - amount if spot >= at + amount else spot)
        else:
            self._items[change.index] = self._row_item(source, change.index, caption, picture)
            self._pictures.pop(change.index, None)
        self._layout()
        self._announce()

    @staticmethod
    def _row_item(source: models.Model, index: int, caption: str, picture: str) -> dict[str, str]:
        return {"text": source.text(index, caption), "image": str(source.value(index, picture) or "") if picture else ""}

    # -- the picture of a tile
    def _picture(self, index: int) -> tk.PhotoImage | None:
        if index in self._pictures:
            return self._pictures[index]
        path = self._items[index]["image"]
        image: tk.PhotoImage | None = None
        if path:
            try:
                if path.startswith(IMAGE_PREFIX) and path[len(IMAGE_PREFIX):].partition("/")[0] in self._lists:
                    list_name, _, name = path[len(IMAGE_PREFIX):].partition("/")
                    image = self._lists[list_name][name]
                elif self._loader is not None:
                    image = self._loader(path)
                else:
                    image = tk.PhotoImage(master=self, file=path)
            except (tk.TclError, KeyError, OSError):
                image = None  # a missing file shows the caption only
        if image is not None:
            factor = math.ceil(max(image.width(), image.height()) / max(1, self._icon))
            if factor > 1:
                image = image.subsample(factor, factor)
        self._pictures[index] = image
        return image

    # -- looks
    def apply_palette(self, palette: dict[str, str] | None) -> None:
        """Colours the designer chose for the preview; a running program gets them from its theme."""
        self._override = palette
        self._restyle()

    def _restyle(self) -> None:
        if not self.winfo_exists():
            return
        prefix = look.tree_style(self, self._colours_now()).partition(".")[0]
        self.vbar.configure(style=f"{prefix}.Vertical.TScrollbar")
        self._font = tkfont.Font(font="TkDefaultFont")
        self._font_user.configure(font=self._font)
        self._captions.clear()
        self._paint_panel(not self.shadow and self._has_focus())
        self._layout()

    def _colours_now(self) -> dict[str, str]:
        """The colours of the view; behind raised tiles it is the parent of the view that shows."""
        palette = self.palette()
        return {**palette, "surface": look.behind(self, self._override), "tile": palette["surface"]} if self.shadow else {**palette, "tile": palette["surface"]}

    def _paint_panel(self, focused: bool = False) -> None:
        super()._paint_panel(focused)
        if self.shadow:
            back = self._colours_now()["surface"]
            tk.Frame.configure(self, background=back)
            self._backing.paint("" if self._classic else back, "")  # without a fill: a classic box would lie in

    @property
    def _classic(self) -> bool:
        """Whether the style has edges of two tones; see ``paint.Shape``."""
        return paint.shape_of(self).classic

    def _has_focus(self) -> bool:
        try:
            return self.focus_get() is self.canvas
        except KeyError:  # a pop-up of Tk's own has it
            return False

    @property
    def tile_size(self) -> tuple[int, int]:
        """The width and height of a tile with the space around it. The tiles share the width of the view, so they are
        at least as wide as ``tile_width``."""
        pad = look.px(self, 12)
        width = max(self._pitch, look.px(self, self._tile_w))
        height = pad + look.px(self, self._icon) + look.px(self, 8) + self._font.metrics("linespace") * CAPTION_LINES + pad + 2 * self._gap
        return width, height

    @property
    def _gap(self) -> int:
        """The space on each side of a tile; a shadow needs more of it."""
        return look.px(self, 7 if self.shadow else 3)

    @property
    def _margin(self) -> int:
        """The space at the left of the first column: what the tiles leave of the width is shared by both sides."""
        return max(0, (self.canvas.winfo_width() - self._cols * self.tile_size[0]) // 2)

    @property
    def columns(self) -> int:
        """How many tiles fit in a row."""
        return self._cols

    def _layout(self) -> None:
        if not self.winfo_exists():
            return
        self._pitch = 0
        width, height = self.tile_size
        room = self.winfo_width() - 2 * look.px(self, cells.EDGE + 4)
        full = room if self.winfo_width() > 1 else width
        view = self.canvas.winfo_height()
        bar = self.vbar.winfo_reqwidth()
        per_row = max(1, full // width)
        needs_bar = view > 1 and math.ceil(len(self._items) / per_row) * height > view if self._items else False
        self._cols = max(1, (full - bar) // width) if needs_bar else per_row
        self._pitch = (full - bar if needs_bar else full) // self._cols
        if needs_bar:
            self.vbar.grid()
        else:
            self.vbar.grid_remove()
        self._top = max(0, min(self._top, self._max_top()))
        self._hovered = -1
        self._draw()

    def _total_height(self) -> int:
        rows = math.ceil(len(self._items) / self._cols) if self._items else 0
        return rows * self.tile_size[1]

    def _max_top(self) -> int:
        return max(0, self._total_height() - max(1, self.canvas.winfo_height()))

    def _draw(self) -> None:
        if not self.winfo_exists():
            return
        palette = self._colours_now()
        canvas = self.canvas
        canvas.delete("all")
        self._shown = []
        width, height = self.tile_size
        view_h = canvas.winfo_height()
        canvas.configure(background=palette["surface"])
        self._show_empty("" if self._items else self.empty_text)
        if view_h <= 1:
            return
        first = self._top // height
        last = min(len(self._items) - 1, ((self._top + view_h) // height + 1) * self._cols - 1)
        if len(self._pictures) > max(PICTURE_CACHE, 2 * (last - first * self._cols + 1)):
            self._pictures.clear()  # between frames: a picture that is on the canvas must stay alive until the next one
        focused = self._has_focus()
        for index in range(first * self._cols, last + 1):
            self._draw_tile(index, palette, focused)
        total = self._total_height()
        if total > view_h:
            self.vbar.set(self._top / total, min(1.0, (self._top + view_h) / total))
        else:
            self.vbar.set(0.0, 1.0)

    def _box(self, index: int, palette: dict[str, str], focused: bool) -> tuple[str, str, float]:
        """The fill, outline and outline width of a tile."""
        over = index == self._hovered
        ring = look.px(self, 2)
        if self._classic:  # a chosen tile is filled like a chosen row; a raised one is grey like every raised thing
            if index in self._selected:
                return look.chosen(self, palette, focused)[0], "", ring
            lit = look.lit(self, palette)
            fill = palette["window"] if self.shadow else lit if over and lit != palette["surface"] else ""
            return fill, palette["text_muted"] if index == self._cursor and focused else "", look.px(self, 1)
        if index in self._selected:
            if paint.shape_of(self).contrast:  # filled, with the ring of the cursor in the colour that reads on it
                return palette["accent"], palette["accent_text" if index == self._cursor and focused else "accent"], ring
            return palette["accent_soft"], palette["accent"], ring if index == self._cursor and focused else look.px(self, 3) / 2
        fill = palette["hover"] if over else palette["tile"] if self.shadow else ""
        if index == self._cursor and focused:
            return fill, palette["text_muted"], look.px(self, 1)
        return fill, palette["border"] if self.shadow else "", look.px(self, 1)

    def _draw_tile(self, index: int, palette: dict[str, str], focused: bool) -> None:
        canvas, tag = self.canvas, f"tile{index}"
        width, height = self.tile_size
        row, column = divmod(index, self._cols)
        gap, pad, icon = self._gap, look.px(self, 12), look.px(self, self._icon)
        x, y = self._margin + column * width, row * height - self._top
        middle = x + width // 2
        fill, edge, thick = self._box(index, palette, focused)
        if fill or edge:
            shadow = look.px(self, 6) if self.shadow else 0
            drop = paint.shadow_pad(shadow)
            box = paint.box(self, width - 2 * gap, height - 2 * gap, look.px(self, 8), fill, edge, thick, shadow, 0.14,
                            relief=("pressed" if index in self._selected else "raised") if self.shadow else "")
            self._shown.append(box)
            canvas.create_image(x + gap - drop, y + gap - drop, image=box, anchor="nw", tags=tag)
        picture = self._picture(index)
        if picture is None:
            plate = paint.box(self, icon, icon, look.px(self, 8), palette["surface_alt"])
            sign = icons.image(self, "image", max(12, icon // 2), palette["text_disabled"])
            self._shown.append(plate)
            canvas.create_image(middle, y + gap + pad + icon // 2, image=plate, tags=tag)
            picture = sign
        canvas.create_image(middle, y + gap + pad + icon // 2, image=picture, tags=tag)
        if not self.enabled:
            veil = paint.polygon(self, icon, icon, [(0, 0), (icon, 0), (icon, icon), (0, icon)], fill=palette["tile"], opacity=0.6)
            self._shown.append(veil)
            canvas.create_image(middle, y + gap + pad + icon // 2, image=veil, tags=tag)
        room = width - 2 * gap - look.px(self, 12)
        text = self._items[index]["text"]
        caption = self._captions.get((text, room))
        if caption is None:
            if len(self._captions) > 5000:
                self._captions.clear()
            caption = self._captions[text, room] = wrap_caption(self._font, text, room)
        ink = look.chosen(self, palette, focused)[1] if look.solid(self) and index in self._selected else palette["text"]
        canvas.create_text(middle, y + gap + pad + icon + look.px(self, 8), text=caption, anchor="n", justify="center", font=self._font,
                           fill=ink if self.enabled else palette["text_disabled"], tags=tag)

    def _hover(self, index: int | None) -> None:
        """Shade the tile under the pointer; only the two tiles that change are drawn again."""
        now = -1 if index is None or not self.enabled else index
        before, self._hovered = self._hovered, now
        if now == before:
            return
        palette, focused = self._colours_now(), self._has_focus()
        for spot in (before, now):
            if self.canvas.find_withtag(f"tile{spot}") and spot < len(self._items):
                self.canvas.delete(f"tile{spot}")
                self._draw_tile(spot, palette, focused)
        if len(self._shown) > 1000:
            self._draw()

    # -- scrolling
    def _yview(self, what: str, amount: str, unit: str | None = None) -> None:
        if what == "moveto":
            self._scroll_to(round(float(amount) * self._total_height()))
        else:
            step = int(float(amount)) * (max(1, self.canvas.winfo_height() - self.tile_size[1]) if unit == "pages" else WHEEL_STEP)
            self._scroll_to(self._top + step)

    def _scroll_to(self, top: int) -> None:
        top = max(0, min(top, self._max_top()))
        if top != self._top:
            self._top = top
            self._hovered = -1
            self._draw()

    def _wheel(self, event: tk.Event) -> str:
        up = event.num == 4 or getattr(event, "delta", 0) > 0
        self._scroll_to(self._top + (-WHEEL_STEP if up else WHEEL_STEP) * 2)
        return "break"

    def see(self, index: int) -> None:
        """Scroll as little as needed to show a tile."""
        if not 0 <= index < len(self._items):
            return
        _width, height = self.tile_size
        row = index // self._cols
        top, bottom = row * height, (row + 1) * height
        view = self.canvas.winfo_height()
        if top < self._top:
            self._scroll_to(top)
        elif bottom > self._top + view:
            self._scroll_to(bottom - view)

    # -- selection
    @property
    def selection(self) -> list[int]:
        return sorted(self._selected)

    @property
    def selected_items(self) -> list[dict[str, str]]:
        return [dict(self._items[i]) for i in self.selection]

    @property
    def cursor(self) -> int:
        return self._cursor

    @property
    def value(self) -> list[int]:
        return self.selection

    @value.setter
    def value(self, indexes: Iterable[int] | None) -> None:
        wanted = {int(i) for i in indexes or ()}
        if any(not 0 <= i < len(self._items) for i in wanted):
            raise ValueError("A selected tile is not in the view")
        self._selected = wanted if self.selectmode == "extended" else set(sorted(wanted)[:1])
        self._cursor = self._anchor = min(self._selected, default=-1)
        self._draw()
        self._announce()

    def select(self, index: int, extend: bool = False, toggle: bool = False) -> None:
        if self.selectmode == "none" or not 0 <= index < len(self._items):
            return
        if self.selectmode == "browse":
            extend = toggle = False
        if extend and self._anchor >= 0:
            low, high = sorted((self._anchor, index))
            self._selected = set(range(low, high + 1))
        elif toggle:
            self._selected ^= {index}
            self._anchor = index
        else:
            self._selected = {index}
            self._anchor = index
        self._cursor = index
        self.see(index)
        self._draw()
        self._announce()

    def _announce(self) -> None:
        if self.on_select is not None:
            self.on_select(self.selection)
        self._changed()

    def _index_at(self, x: int, y: int) -> int | None:
        width, height = self.tile_size
        column = (x - self._margin) // width
        if not 0 <= column < self._cols:
            return None
        index = ((y + self._top) // height) * self._cols + column
        return index if 0 <= index < len(self._items) else None

    def _press(self, event: tk.Event) -> str:
        self.canvas.focus_set()
        if not self.enabled:
            return "break"
        index = self._index_at(event.x, event.y)
        if index is None:
            if self._selected and not (event.state & 0x5):
                self._selected.clear()
                self._draw()
                self._announce()
            return "break"
        self.select(index, extend=bool(event.state & 0x1), toggle=bool(event.state & 0x4))
        return "break"

    def _double(self, event: tk.Event) -> str:
        if not self.enabled:
            return "break"
        index = self._index_at(event.x, event.y)
        if index is not None:
            self.select(index)
            if self.on_activate is not None:
                self.on_activate(index)
        return "break"

    def _key(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        count = len(self._items)
        key, shift, control = event.keysym, bool(event.state & 0x1), bool(event.state & 0x4)
        if key in {"Left", "Right", "Up", "Down", "Home", "End", "Prior", "Next"}:
            if not count:
                return "break"
            if self._cursor < 0:
                target = 0 if key in {"Right", "Down", "Home", "Next"} else count - 1
            else:
                page = max(1, self.canvas.winfo_height() // self.tile_size[1]) * self._cols
                step = {"Left": -1, "Right": 1, "Up": -self._cols, "Down": self._cols, "Prior": -page, "Next": page}
                target = 0 if key == "Home" else count - 1 if key == "End" else self._cursor + step[key]
            target = max(0, min(count - 1, target))
            if control and self.selectmode == "extended":
                self._cursor = target
                self.see(target)
                self._draw()
            else:
                self.select(target, extend=shift)
            return "break"
        if key in {"Return", "KP_Enter"} and self._cursor >= 0:
            if self.on_activate is not None:
                self.on_activate(self._cursor)
            return "break"
        if key == "space" and self._cursor >= 0 and self.selectmode == "extended":
            self.select(self._cursor, toggle=True)
            return "break"
        if key in {"a", "A"} and control and self.selectmode == "extended":
            self._selected = set(range(count))
            self._draw()
            self._announce()
            return "break"
        if key == "Escape" and self._selected:
            self._selected.clear()
            self._draw()
            self._announce()
            return "break"
        return None

    def _apply_enabled(self) -> None:
        self._state = "normal" if self.enabled else "disabled"
        self._draw()


__all__ = ["TileView", "wrap_caption"]
