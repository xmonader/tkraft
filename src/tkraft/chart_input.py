"""How a ``chart`` answers the mouse and the keyboard: the tooltip, zooming, panning, the strip below it and the legend.
Standard library only. ``ChartInput`` is the part of ``Chart`` that does this; it is of no use alone.

Mouse: drag over the chart to zoom to that range, turn the wheel to zoom at the pointer, drag with Shift, Control or the
middle button to pan, double click for the whole range. Click a legend entry to hide or show its series.
Keys: plus and minus zoom, 0 shows the whole range, the arrows move a zoomed chart. Shift and the arrows, or the arrows alone
when the chart is not zoomed, move from value to value, and Return clicks the one that is marked. L goes to the legend, where the
arrows choose an entry and Space hides or shows it; Escape leaves it.
"""

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from typing import Any

from . import look as look
from . import paint as paint
from .chart_data import extent, runs_of, thin_runs
from .chart_paint import Painter
from .chart_plot import Plane, Spot
from .chart_scene import Block, Path, Sheet, Text, clip_run
from .ctl import Control
from .input import wheel_units

SLACK = 4  # design pixels the pointer may move during a click
MOST_ROWS = 12  # series in a tooltip
SHIFT, CONTROL = 0x1, 0x4
Box = tuple[float, float, float, float]


@dataclass
class _Press:
    """What the mouse button went down on, and the view at that moment."""

    what: str  # plot, pan, legend, reset, or strip-start, strip-end, strip
    x: float
    y: float
    view: tuple[float, float]
    view_y: tuple[float, float] | None = None
    name: str = ""
    moved: bool = False
    double: bool = False


def _within(box: Box, x: float, y: float) -> bool:
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


class ChartInput(Control):
    """The behaviour of a chart. ``Chart`` supplies the data, the view and the drawing."""

    zoom: bool
    overview: bool
    view: tuple[float, float] | None
    view_y: tuple[float, float] | None
    on_click: Any
    _plot: Any
    _sheet: Sheet | None
    _painter: Painter
    _entries: list[tuple[str, Box]]

    def _init_input(self) -> None:
        self._tip: Spot | None = None  # what the tooltip on screen is about
        self._tip_box: Box = (0, 0, 0, 0)
        self._pointer: tuple[float, float] | None = None
        self._press: _Press | None = None
        self._dragging = False  # whether the last time the button was down was a drag
        self._cursor: Spot | None = None  # where the keyboard is
        self._series_at = 0  # which of the values there Return clicks
        self._entry: int | None = None  # the legend entry the keyboard is on
        self._reset_box: Box = (0, 0, 0, 0)
        self._strip: Box = (0, 0, 0, 0)
        self._over_reset = False
        for sequence, handler in (
            ("<Motion>", self._hover), ("<Leave>", self._left), ("<ButtonPress-1>", self._pressed), ("<B1-Motion>", self._dragged),
            ("<ButtonRelease-1>", self._released), ("<Double-Button-1>", self._doubled), ("<ButtonPress-2>", self._pressed),
            ("<B2-Motion>", self._dragged), ("<ButtonRelease-2>", self._released), ("<MouseWheel>", self._wheel), ("<Button-4>", self._wheel),
            ("<Button-5>", self._wheel), ("<KeyPress>", self._key),
        ):
            self.listen(sequence, handler)

    # -- what Chart supplies ---------------------------------------------------------------

    def full_range(self) -> tuple[float, float]:
        raise NotImplementedError

    def set_view(self, start: float, end: float, y: tuple[float, float] | None = None) -> bool:
        raise NotImplementedError

    def reset_zoom(self) -> None:
        raise NotImplementedError

    def toggle(self, name: str) -> None:
        raise NotImplementedError

    def pan(self, part: float, part_y: float = 0.0) -> bool:
        raise NotImplementedError

    def zoom_by(self, factor: float, at: float | None = None) -> bool:
        raise NotImplementedError

    # -- the tooltip -----------------------------------------------------------------------

    def _hover(self, event: tk.Event) -> None:
        x, y = event.x, event.y
        self._pointer = (x, y)
        self._point_out(x, y)
        entry = self._entry_at(x, y)
        strip = self._strip_part(x, y) if self.enabled else ""
        wanted = "hand2" if self.enabled and (entry or self._on_reset(x, y)) else "sb_h_double_arrow" if strip in ("strip-start", "strip-end") else "fleur" if strip else ""
        if str(self.cget("cursor")) != wanted:
            self.configure(cursor=wanted)
        if self._on_reset(x, y) != self._over_reset:
            self._over_reset = not self._over_reset
            self._draw_reset()

    def _left(self, _event: tk.Event) -> None:
        self._pointer = None
        if self._over_reset:
            self._over_reset = False
            self._draw_reset()
        self._hide_tip()

    def _point_out(self, x: float, y: float) -> None:
        spot = self._plot.find(x, y) if self._plot is not None and not self._on_reset(x, y) else None
        if spot is None:
            self._hide_tip()
        else:
            self._show(spot, x, y)

    def _show(self, spot: Spot, x: float, y: float) -> None:
        """Mark a spot and put the tooltip beside (x, y)."""
        if spot != self._tip:
            self._hide_tip()
            self._tip = spot
            behind, front = self._plot.mark(spot)
            self._painter.layer("mark", behind)
            self._painter.layer("points", front)
            self._draw_tip(spot)
        self._move_tip(x, y)

    def _again(self) -> None:
        """After a redraw: the tooltip for what is under the pointer or the keyboard now."""
        self._tip = None
        self.delete("tip")
        if self._press is not None and self._press.moved:
            return
        if self._pointer is not None:
            self._point_out(*self._pointer)
        elif self._cursor is not None and self._focused and self._plot is not None:
            hits = self._plot.hits_of(self._cursor) if self._valid(self._cursor) else []
            if hits:
                self._show(self._cursor, *self._plot.place(self._cursor))
            else:
                self._cursor = None

    def _valid(self, spot: Spot) -> bool:
        tracks = [track for track in self._plot.tracks if not spot.track or track.name == spot.track]
        return bool(tracks) and all(0 <= spot.index < len(track.values) for track in tracks)

    def _tip_text(self, x: float, y: float, text: str, colour: str, font: Any, anchor: str, *tags: str) -> int:
        return self.create_text(x, y, text=text, anchor=anchor, fill=colour, font=font, tags=("tip", "tiptext", *tags))  # type: ignore[call-overload,no-any-return]

    def _draw_tip(self, spot: Spot) -> None:
        """A small card with the label, and a dot, name and value for each series."""
        assert self._sheet is not None
        title, rows = self._plot.tip(spot)
        if len(rows) > MOST_ROWS:
            rows = [*rows[:MOST_ROWS], ("", f"and {len(rows) - MOST_ROWS} more", "")]
        colours = look.colours(self, self._override)
        px, fit = self.px, self._sheet.fit
        plain, bold = self.font(0.9), self.font(0.9, "bold")
        # Laid out around (0, 0): text first, as its size decides that of the card.
        pad, line, dot = px(10), plain.metrics("linespace") + px(4), px(8)
        room = max(60, self.winfo_width() - 8 - 2 * pad)
        self._tip_text(pad, pad, fit(title, min(room, px(320)), weight="bold"), colours["text"], bold, "nw")
        shown = [(colour, fit(name, room * 0.55), fit(value, room * 0.4, weight="bold")) for colour, name, value in rows]
        names, values = max((plain.measure(name) for _c, name, _v in shown), default=0), max((bold.measure(value) for *_x, value in shown), default=0)
        beside = dot + px(6) if any(colour for colour, *_x in shown) else 0
        right = max(pad + beside + names + px(18) + values, self.bbox("tiptext")[2])
        self._pictures = []
        for number, (colour, name, value) in enumerate(shown):
            y = pad + line * (number + 1) + line / 2
            self._tip_text(pad + beside, y, name, colours["text_muted"], plain, "w", "tipname")
            if value:
                self._tip_text(right, y, value, colours["text"], bold, "e")
            if colour:
                self.disc(pad + dot / 2, y, dot / 2, colour, tags="tip")
        wide, high = right + pad, pad * 2 + line * (len(shown) + 1) - px(4)
        if self.classic:  # the pale yellow note of the old desktops, with a dark line and no shadow
            self.round_rect(0, 0, wide, high, 0, look.TIP, colours["text"], px(1), "tip tipcard")
        else:
            self.round_rect(0, 0, wide, high, px(8), colours["surface"], colours["border"], px(1), "tip tipcard", px(8))
        self.tag_lower("tipcard", self.find_withtag("tiptext")[0])
        self._tip_box = (0.0, 0.0, wide, high)

    def _move_tip(self, x: float, y: float) -> None:
        """Beside the pointer, on the side with room, and inside the chart."""
        left, top, wide, high = self._tip_box
        gap = self.px(14)
        to_x = x + gap if x + gap + wide <= self.winfo_width() - 4 else x - gap - wide
        to_x, to_y = round(max(4, min(to_x, self.winfo_width() - wide - 4))), round(max(4, min(y - high / 2, self.winfo_height() - high - 4)))
        self.move("tip", to_x - left, to_y - top)
        self.tag_raise("tip")
        self._tip_box = (to_x, to_y, wide, high)

    def _hide_tip(self) -> None:
        self.delete("tip")
        self._painter.layer("mark", [])
        self._painter.layer("points", [])
        self._tip = None

    # -- the mouse -------------------------------------------------------------------------

    def _on_reset(self, x: float, y: float) -> bool:
        return self.enabled and self._reset_box[2] > 0 and _within(self._reset_box, x, y)

    def _entry_at(self, x: float, y: float) -> str:
        return next((name for name, box in self._entries if _within(box, x, y)), "")

    def _strip_part(self, x: float, y: float) -> str:
        left, top, right, bottom = self._strip
        if right <= left or not (top <= y <= bottom and left - self.px(8) <= x <= right + self.px(8)):
            return ""
        start, end = self._window()
        near = self.px(7)
        if min(abs(x - start), abs(x - end)) <= near:
            return "strip-start" if abs(x - start) < abs(x - end) else "strip-end"
        return "strip"

    def _pressed(self, event: tk.Event) -> None:
        if not self.enabled:
            return
        x, y, plot = event.x, event.y, self._plot  # without a plot the legend is still there: everything may be hidden
        entry, strip = self._entry_at(x, y), self._strip_part(x, y)
        view = self.view or self.full_range()
        if event.num == 2:
            what = "pan" if self.zoom and plot is not None and plot.zoomable and plot.inside(x, y) else ""
        elif self._on_reset(x, y):
            what = "reset"
        elif entry:
            what = "legend"
        elif strip:
            what = strip
            start, end = self._window()
            if strip == "strip" and not start <= x <= end:  # the window comes to the pointer first
                full = self.full_range()
                middle = full[0] + (x - self._strip[0]) / (self._strip[2] - self._strip[0]) * (full[1] - full[0])
                half = (view[1] - view[0]) / 2
                self.set_view(middle - half, middle + half)
                view = self.view or full
        elif plot is not None and plot.inside(x, y):
            what = "pan" if self.zoom and plot.zoomable and int(event.state) & (SHIFT | CONTROL) else "plot"
        else:
            what = ""
        view_y = self.view_y
        if what == "pan" and view_y is None and self.kind == "scatter":  # type: ignore[attr-defined]
            view_y = plot.sides["left"][:2]
        self._press = _Press(what, x, y, view, view_y, entry) if what else None

    def _dragged(self, event: tk.Event) -> None:
        press = self._press
        if press is None or self._plot is None:
            return
        if not press.moved:
            if max(abs(event.x - press.x), abs(event.y - press.y)) < self.px(SLACK):
                return
            press.moved = True
            self._hide_tip()
        if press.what == "plot" and self.zoom and self._plot.zoomable:
            self._draw_selection(self._selection(event.x, event.y))
        elif press.what == "pan":
            self._drag_view(press, event.x - press.x, event.y - press.y)
        elif press.what.startswith("strip"):
            left, _top, right, _bottom = self._strip
            full = self.full_range()
            by = (event.x - press.x) / (right - left) * (full[1] - full[0])
            start, end = press.view
            if press.what == "strip-start":
                start = min(start + by, end)
            elif press.what == "strip-end":
                end = max(end + by, start)
            else:
                by = min(max(by, full[0] - start), full[1] - end)
                start, end = start + by, end + by
            self.set_view(start, end)

    def _drag_view(self, press: _Press, across: float, down: float) -> None:
        plot, (_left, top, _right, base) = self._plot, self._plot.area
        start, end = press.view
        by = -(down if plot.flip else across) / plot.length * (end - start)
        full = self.full_range()
        by = min(max(by, full[0] - start), full[1] - end)
        y = None
        if press.view_y is not None and self.view_y is not None and not plot.sides["left"].log:
            lift = down / (base - top) * (press.view_y[1] - press.view_y[0])
            y = press.view_y[0] + lift, press.view_y[1] + lift
        self.set_view(start + by, end + by, y)

    def _released(self, event: tk.Event) -> None:
        press, self._press = self._press, None
        self._dragging = press is not None and press.moved
        if press is None or (self._plot is None and press.what != "legend"):
            return
        self._painter.layer("select", [])
        if press.moved:
            if press.what == "plot" and self.zoom and self._plot.zoomable:
                self._zoom_to_box(self._selection(event.x, event.y, press))
            return
        if press.double and press.what != "legend":
            if self.zoom or self.overview:
                self.reset_zoom()
        elif press.what == "reset":
            if self._on_reset(event.x, event.y):
                self.reset_zoom()
        elif press.what == "legend":
            if self._entry_at(event.x, event.y) == press.name:
                self.toggle(press.name)
        elif press.what == "plot" and event.num == 1 and self.on_click is not None:
            hit = self._plot.pick(event.x, event.y)
            if hit is not None:
                self.on_click(hit.series, hit.index, hit.value)

    def _doubled(self, event: tk.Event) -> None:
        """The second press of a double click. After a drag it is the start of another one: Tk goes by time and place only."""
        after_drag = self._dragging
        self._pressed(event)
        if self._press is not None:
            self._press.double = not after_drag

    def _selection(self, x: float, y: float, press: _Press | None = None) -> Box:
        """The part of the plot between where the button went down and (x, y): all of its height, but for a scatter chart."""
        press = press or self._press
        assert press is not None
        left, top, right, base = self._plot.area
        x0, x1 = sorted((min(right, max(left, press.x)), min(right, max(left, x))))
        y0, y1 = sorted((min(base, max(top, press.y)), min(base, max(top, y))))
        if self._plot.flip:
            return left, y0, right, y1
        return (x0, y0, x1, y1) if self.kind == "scatter" else (x0, top, x1, base)  # type: ignore[attr-defined]

    def _draw_selection(self, box: Box) -> None:
        assert self._sheet is not None
        colours, sheet = self._sheet.colours, self._sheet
        x0, y0, x1, y1 = (round(edge) for edge in box)
        tint = "" if sheet.classic else sheet.blend(sheet.back, colours["accent"], 0.14)  # a classic style draws the line alone
        self._painter.layer("select", [Block(x0, y0, max(x1, x0 + 2), max(y1, y0 + 2), tint, border=colours["text" if sheet.classic else "accent"])])

    def _zoom_to_box(self, box: Box) -> None:
        plot = self._plot
        least = self.px(6)
        if (box[3] - box[1] if plot.flip else box[2] - box[0]) < least:
            return
        start, end = sorted((plot.unit(box[0], box[1]), plot.unit(box[2], box[3])))
        y = None
        if self.kind == "scatter" and box[3] - box[1] >= least:  # type: ignore[attr-defined]
            y = plot.value_at(box[3]), plot.value_at(box[1])
        self.set_view(start, end, y)

    def _wheel(self, event: tk.Event) -> str | None:
        """Zoom at the pointer. What the chart has no use for goes on to the page around it."""
        if not self.enabled or not self.zoom or self._plot is None or not self._plot.zoomable or not self._plot.inside(event.x, event.y):
            return None
        units = wheel_units(event, self.tk.call("tk", "windowingsystem"))
        if not units:
            return None
        done = self.zoom_by(0.8 if units < 0 else 1.25, self._plot.unit(event.x, event.y))
        return "break" if done or units < 0 else None

    # -- the keyboard ----------------------------------------------------------------------

    def _key(self, event: tk.Event) -> str | None:
        if not self.enabled or int(event.state) & CONTROL and event.keysym not in ("Up", "Down"):
            return None
        key, shift = event.keysym, bool(int(event.state) & SHIFT)
        if self._entry is not None and self._entries:
            self._entry = min(self._entry, len(self._entries) - 1)
            return self._legend_key(key)
        self._entry = None  # the legend is gone, with the series or for want of room
        if key in ("l", "L") and self._entries:
            self._entry = 0
            self._hide_tip()
            self._draw_focus()
            return "break"
        if self._plot is None:
            return None
        moves = (self.zoom or self.overview) and self._plot.zoomable
        if key in ("plus", "equal", "KP_Add") and moves:
            self.zoom_by(0.8)
        elif key in ("minus", "KP_Subtract") and moves:
            self.zoom_by(1.25)
        elif key in ("0", "KP_0") and moves:
            self.reset_zoom()
        elif key in ("Left", "Right", "Up", "Down"):
            ahead = key in ("Right", "Down")
            flip = self._plot.zoomable and self._plot.flip
            along = key in (("Up", "Down") if flip else ("Left", "Right"))
            if int(event.state) & CONTROL:
                return "break" if moves and self.view_y is not None and self.pan(0.0, -0.1 if ahead else 0.1) else None
            if along and self.view is not None and moves and not shift:
                self.pan(0.1 if ahead else -0.1)
            elif along:
                self._step(1 if ahead else -1)
            else:
                self._turn(1 if ahead else -1)
        elif key in ("Return", "KP_Enter", "space") and self._cursor is not None:
            hits = self._plot.hits_of(self._cursor) if self._valid(self._cursor) else []
            if hits and self.on_click is not None:
                hit = hits[self._series_at % len(hits)]
                self.on_click(hit.series, hit.index, hit.value)
        elif key == "Escape" and self._cursor is not None:
            self._cursor = None
            self._hide_tip()
        else:
            return None
        return "break"

    def _legend_key(self, key: str) -> str | None:
        assert self._entry is not None
        count = len(self._entries)
        if key in ("Left", "Up"):
            self._entry = (self._entry - 1) % count
        elif key in ("Right", "Down"):
            self._entry = (self._entry + 1) % count
        elif key in ("space", "Return", "KP_Enter"):
            self.toggle(self._entries[self._entry][0])
        elif key in ("Escape", "l", "L"):
            self._entry = None
        else:
            return None
        self._draw_focus()
        return "break"

    def _step(self, delta: int) -> None:
        self._pointer = None
        self._cursor = self._plot.step(self._cursor if self._cursor is None or self._valid(self._cursor) else None, delta)
        if self._cursor is not None:
            self._show(self._cursor, *self._plot.place(self._cursor))

    def _turn(self, delta: int) -> None:
        """Another series: the next point cloud or row, or the next value that Return clicks at the same label."""
        if self._cursor is None or not self._valid(self._cursor):
            self._step(1)
            return
        if self._cursor.track:
            self._cursor = self._plot.step(self._cursor, 1, delta)
            self._pointer = None
            self._show(self._cursor, *self._plot.place(self._cursor))
            return
        hits = self._plot.hits_of(self._cursor)
        if len(hits) > 1:
            self._series_at = (self._series_at + delta) % len(hits)
            self._emphasize(hits[self._series_at].series)

    def _emphasize(self, name: str) -> None:
        """Colour the name in the tooltip of the series that Return would click."""
        assert self._sheet is not None
        wanted = self._sheet.fit(name, max(60, self.winfo_width() - 8 - 2 * self.px(10)) * 0.55)
        for item in self.find_withtag("tipname"):
            chosen = self.itemcget(item, "text") == wanted
            self.itemconfigure(item, fill=self._sheet.colours["accent" if chosen else "text_muted"])

    # -- focus, the reset button and the strip ---------------------------------------------

    def _focus(self, focused: bool) -> None:
        self._focused = focused
        if not focused:
            self._entry = None
            if self._pointer is None:
                self._cursor = None
                self._hide_tip()
        self._draw_focus()

    def _focus_parts(self) -> list[Any]:
        if not self._focused or not self.enabled or self._sheet is None or self.winfo_width() < 40:
            return []
        if self._entry is not None and self._entries:
            self._entry = min(self._entry, len(self._entries) - 1)
            box = self._entries[self._entry][1]
        else:
            box = (0, 0, self.winfo_width(), self.winfo_height())
        x0, y0, x1, y1 = (round(edge) for edge in box)
        return [Block(x0, y0, x1, y1, "", "all", self.px(6), self._sheet.colours["accent"], "ring", 2)]

    def _draw_focus(self) -> None:
        self._painter.layer("focus", self._focus_parts())

    def _reset_parts(self) -> list[Any]:
        """A small button at the top right of the axes while less than everything is shown."""
        self._reset_box = (0, 0, 0, 0)
        sheet, plot = self._sheet, self._plot
        if sheet is None or plot is None or not isinstance(plot, Plane) or not plot.fits or (self.view is None and self.view_y is None):
            return []
        text, (_left, top, right, _base) = "Reset zoom", plot.area
        wide, high = sheet.measure(text, 0.85) + self.px(16), sheet.line + self.px(6)
        x1, y0 = round(right - self.px(4)), round(max(2, top - high - self.px(2)) if self.title else top + self.px(4))  # type: ignore[attr-defined]
        self._reset_box = (x1 - wide, y0, x1, y0 + high)
        fill = sheet.colours["hover" if self._over_reset else "surface"]
        if sheet.classic:  # a small grey button
            return [Block(x1 - wide, y0, x1, y0 + high, sheet.colours["window"], "all", self.px(6), tag="reset", relief="raised"),
                    Text(x1 - wide / 2, y0 + high / 2, text, sheet.colours["text" if self.enabled else "text_disabled"], factor=0.85, tag="reset")]
        return [Block(x1 - wide, y0, x1, y0 + high, fill, "all", self.px(6), sheet.colours["border"], "reset"),
                Text(x1 - wide / 2, y0 + high / 2, text, sheet.colours["text" if self.enabled else "text_disabled"], factor=0.85, tag="reset")]

    def _draw_reset(self) -> None:
        self._painter.layer("button", self._reset_parts())
        self.tag_raise("tip")

    def _window(self) -> tuple[float, float]:
        """The left and right edge of the view in the strip."""
        left, _top, right, _bottom = self._strip
        full = self.full_range()
        start, end = self.view or full
        scale = (right - left) / (full[1] - full[0])
        return left + (start - full[0]) * scale, left + (end - full[0]) * scale

    def _strip_parts(self, sheet: Sheet, plot: Plane, top: float, bottom: float) -> None:
        """All of the data in small, with the part that is in view marked in it."""
        left, _top, right, _base = plot.area
        self._strip = (left, top, right, bottom)
        full = self.full_range()
        start, end = (round(edge) for edge in self._window())
        colours = sheet.colours
        strip, window = sheet.blend(sheet.back, colours["text"], 0.05), sheet.blend(sheet.back, colours["accent"], 0.18)
        if sheet.classic:  # plain colours: a grey track with the part in view in white
            strip, window = colours["surface_alt"], colours["surface"]
        sheet.add("window", Block(round(left), round(top), round(right), round(bottom), strip, tag="strip"),
                  Block(start, round(top), max(end, start + 1), round(bottom), window, tag="window"))
        found, lines = [], []
        for track in plot.tracks:
            values = track.closes if track.mark == "candle" else track.highs if track.stacked else track.values
            part = extent(values, 0, len(values), track.whole or track.stacked)
            if part:
                found.append(part)
                lines.append((track, values))
        if found:
            low, high = min(low for low, _high in found), max(high for _low, high in found)
            low = min(low, 0.0) if any(track.mark in ("bar", "area", "line") for track, _values in lines) else low
            room, pad = bottom - top - 6, 3
            scale_x, scale_y = (right - left) / (full[1] - full[0]), room / ((high - low) or 1.0)

            def at(x: float, value: float) -> tuple[float, float]:
                return left + (x - full[0]) * scale_x, bottom - pad - (value - low) * scale_y

            for track, values in lines:
                colour = sheet.shade(track.number, track.colour)
                if track.mark == "point":
                    step = max(1, len(values) // 400)
                    for x, value in list(zip(track.xs, values))[::step]:
                        if value is not None:
                            px_x, px_y = (round(place) for place in at(x, value))
                            if left <= px_x <= right:
                                sheet.add("overview", Block(px_x - 1, px_y - 1, px_x + 1, px_y + 1, colour, tag="small"))
                    continue
                count = max(1, round(right - left))
                whole = track.whole or track.stacked
                runs = (thin_runs(track.xs, values, 0, len(values), whole, full[0], (full[1] - full[0]) / count, count) if len(values) > 3 * count
                        else runs_of(track.xs, values, 0, len(values)))
                for run in runs:
                    if len(run) > 1:
                        for piece in clip_run([at(x, value) for _index, x, value in run], self._strip):
                            sheet.add("overview", Path(tuple(piece), colour, 1, tag="small"))
        middle, reach, half = (top + bottom) / 2, self.px(8), max(1, self.px(2))
        for edge in (start, end):
            if sheet.classic:  # a raised grey handle
                wide = self.px(4)
                sheet.add("grips", Block(edge - wide, round(top), edge + wide, round(bottom), colours["window"], "all", half, tag="grip", relief="raised"))
                continue
            sheet.add("grips", Block(edge - half, round(middle - reach), edge + half, round(middle + reach), colours["accent"], "all", half, tag="grip"))


__all__ = ["ChartInput"]
