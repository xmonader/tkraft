"""Chart: line, bar, pie and donut charts drawn on a Canvas. Standard library only.

    chart = Chart(parent, kind="bar", title="Sales", x_label="Month", y_label="Units")
    chart.set_data(["Jan", "Feb", "Mar"], {"North": [4, 6, 5], "South": [3, 2, 7]})
    chart.bind_model(self.orders.model, x="month", y=["north", "south"])    # a batch 7 model or a list of dicts

The chart redraws when it is resized, when its model changes and when the theme goes light or dark. Lines, bar
tops and wedges have smooth edges. While the chart is being resized, or gets new data many times a second,
it is drawn the quick way, and smoothly once that stops. The area under the line of a single
series is shaded; ``area=True`` does it for several, ``area=False`` for none.
Hover a line or bar chart for every value at that label, a pie for the wedge. A value that is empty or not a number leaves a gap (line) or is
left out (bar, pie). Those that are not numbers are counted in ``chart.skipped``, empty ones are not; a pie
leaves out and counts negative values too.
"""

from __future__ import annotations

import math
import time
import tkinter as tk
from collections.abc import Callable, Sequence
from typing import Any

from . import look as look
from . import paint as paint

Point = tuple[float, float]
KINDS = ("line", "bar", "pie", "donut")
ROUND = ("pie", "donut")
SETTLE = 160  # milliseconds without a new size or new data before the smooth drawing
# Categorical colours, the same hues for a light and for a dark background. The order matters: colours that follow
# each other stay apart for colour-blind readers too.
SERIES_LIGHT = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")
SERIES_DARK = ("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263")


def nice_ticks(low: float, high: float, target: int = 5) -> list[float]:
    """Round tick values from at or below ``low`` to at or above ``high`` (about ``target`` of them)."""
    if not (math.isfinite(low) and math.isfinite(high)):
        raise ValueError("axis limits must be finite numbers")
    if high < low:
        low, high = high, low
    if high == low:
        high = low + (abs(low) * 0.1 or 1.0)
    raw = (high - low) / max(1, target)
    magnitude = 10 ** math.floor(math.log10(raw))
    step = next(m * magnitude for m in (1, 2, 2.5, 5, 10) if m * magnitude >= raw)
    first = math.floor(low / step) * step
    count = max(1, math.ceil((high - first) / step - 1e-9))
    digits = max(0, 2 - math.floor(math.log10(step)))
    return [round(first + number * step, digits) + 0.0 for number in range(count + 1)]  # + 0.0: no minus zero


def shown(value: float) -> str:
    if value and (abs(value) < 0.1 or abs(value) >= 1e6):
        return f"{value:.3g}"
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def tick_labels(ticks: Sequence[float]) -> list[str]:
    """Labels for evenly spaced ``ticks``, with as many digits as it takes to tell them apart."""
    step = min((abs(b - a) for a, b in zip(ticks, ticks[1:])), default=0.0) or 1.0
    if step < 1e-4 or max(map(abs, ticks), default=0.0) >= 1e6:
        for digits in range(3, 18):
            labels = [f"{tick:.{digits}g}" for tick in ticks]
            if len(set(labels)) == len(ticks):
                break
        return labels
    decimals = next(d for d in range(8) if d == 7 or all(abs(round(t, d) - t) < step * 1e-3 for t in ticks))
    labels = [f"{tick:,.{decimals}f}" for tick in ticks]
    return [label.rstrip("0").rstrip(".") if "." in label else label for label in labels]


# -- pictures ------------------------------------------------------------------------------


def area_png(width: int, height: int, runs: Sequence[Sequence[tuple[float, float]]], base: float, colour: tuple[int, int, int],
             opacity: float = 0.22) -> bytes:
    """The space between lines and the height ``base``, fading out towards it. The edge along the line is not
    smooth: the line is drawn over it."""
    top = min((y for run in runs for _x, y in run), default=base)
    bottom = max((y for run in runs for _x, y in run), default=base)
    rows = []
    for row in range(height):
        y = row + 0.5
        reach = base - top if y < base else bottom - base
        if not min(top, base) <= y <= max(bottom, base) or reach <= 0:
            rows.append(paint.CLEAR * width)
            continue
        alpha = opacity * (0.1 + 0.9 * min(1.0, abs(base - y) / reach) ** 0.8)
        spans: list[tuple[float, float]] = []
        for run in runs:
            for (x1, y1), (x2, y2) in zip(run, run[1:]):
                low, high = x1, x2
                first, last = (y1 <= y, y2 <= y) if y < base else (y1 >= y, y2 >= y)
                if not first and not last:
                    continue
                if first != last:
                    cross = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
                    low, high = (x1, cross) if first else (cross, x2)
                if spans and low <= spans[-1][1] + 0.01:
                    spans[-1] = (spans[-1][0], high)
                else:
                    spans.append((low, high))
        pixel, line, at = bytes((*colour, round(255 * alpha))), [], 0
        for low, high in spans:
            start, end = max(at, round(low)), min(width, round(high))
            if end > start:
                line += [paint.CLEAR * (start - at), pixel * (end - start)]
                at = end
        rows.append(b"".join([*line, paint.CLEAR * (width - at)]))
    return paint.png(width, height, rows)


def wheel_png(size: int, hole: float, wedges: Sequence[tuple[float, float, tuple[int, int, int]]], gap: float) -> bytes:
    """A pie, or a ring when ``hole`` (the inner radius) is above zero. A wedge is its first and last angle in radians,
    clockwise from the top, and its colour; ``gap`` pixels stay clear between two wedges."""
    middle, radius, turn = size / 2, size / 2 - 0.5, 2 * math.pi
    rays: list[Point] = [] if len(wedges) < 2 else [(math.sin(first), -math.cos(first)) for first, _last, _colour in wedges]

    def shade(x: float, y: float) -> tuple[int, int, int]:
        angle = math.atan2(x, -y) % turn
        return next((colour for first, last, colour in wedges if first <= angle <= last), wedges[-1][2])

    def at(x: float, y: float, close: Sequence[Point] = (), colour: tuple[int, int, int] | None = None) -> bytes:
        away = math.hypot(x, y)
        cover = min(1.0, radius + 0.5 - away, away - hole + 0.5 if hole else 1.0)
        if cover <= 0:
            return paint.CLEAR
        if close:
            cover = min(cover, away - gap / 2 + 0.5)  # all the gaps meet in the middle
        for right, down in close:
            if x * right + y * down > 0:
                cover = min(cover, abs(x * down - y * right) - gap / 2 + 0.5)
        if cover <= 0:
            return paint.CLEAR
        return bytes((*(colour or shade(x, y)), round(255 * cover)))

    rows = []
    for row in range(size):
        y = row + 0.5 - middle
        # Pixels differ near the circles and the gaps only; between those places the row is one colour.
        busy: list[tuple[int, int, Point | None]] = []

        def near(x: float, reach: float, ray: Point | None = None, busy: list[tuple[int, int, Point | None]] = busy) -> None:
            # A flat ray meets the row far outside the picture: a place there may not make the row longer.
            busy.append((min(size, max(0, math.floor(middle + x - reach))), max(0, min(size, math.ceil(middle + x + reach))), ray))

        for circle in (radius, hole):
            if circle and abs(y) <= circle + 1:
                outer, inner = math.sqrt(max(0.0, (circle + 1) ** 2 - y * y)), math.sqrt(max(0.0, (circle - 1) ** 2 - y * y))
                for side in (-1, 1):
                    near(side * (outer + inner) / 2, (outer - inner) / 2 + 1)
        for right, down in rays:
            if y * down >= -(gap + 1):
                if abs(down) > 0.02:
                    near(y * right / down, (gap / 2 + 1) / abs(down) + 1, (right, down))
                elif abs(y) < gap + size * 0.02:
                    near(0, middle, (right, down))
        line, spot = [], 0
        places: list[tuple[int, int, list[Point]]] = []  # what touches is one place, with the rays that cross it
        for first, last, ray in sorted(busy, key=lambda place: place[:2]):
            crossed = [ray] if ray else []
            if places and first <= places[-1][1]:
                before = places.pop()
                first, last, crossed = before[0], max(last, before[1]), before[2] + crossed
            places.append((first, last, crossed))
        for first, last, close in places:
            if first > spot:
                line.append(at((spot + first) / 2 - middle, y) * (first - spot))
            one = None if close or first >= last else shade((first + last) / 2 - middle, y)
            line += [at(column + 0.5 - middle, y, close, one) for column in range(first, last)]
            spot = last
        if spot < size:
            line.append(at((spot + size) / 2 - middle, y) * (size - spot))
        rows.append(b"".join(line))
    return paint.png(size, size, rows)


class _Rows:
    """A list of dicts shaped like the part of a model the chart reads."""

    def __init__(self, rows: Sequence[dict[str, Any]]) -> None:
        self.rows = list(rows)

    def count(self) -> int:
        return len(self.rows)

    def value(self, index: int, key: str) -> Any:
        return self.rows[index].get(key)

    def subscribe(self, _callback: Callable[..., None]) -> Callable[[], None]:
        return lambda: None


class Chart(tk.Canvas):
    SMOOTH_LENGTH = 8000  # all lines together, in design pixels: longer ones take too long to smooth and are too dense to show it

    def __init__(self, master: tk.Misc, kind: str = "line", title: str = "", x_label: str = "", y_label: str = "",
                 legend: bool = True, grid: bool = True, area: bool | None = None, **options: Any) -> None:
        if kind not in KINDS:
            raise ValueError(f"unknown chart kind {kind!r}: choose line, bar, pie or donut")
        options.setdefault("highlightthickness", 0)
        options.setdefault("borderwidth", 0)
        super().__init__(master, **options)
        self.kind, self.title, self.x_label, self.y_label = kind, title, x_label, y_label
        self.legend, self.grid_lines, self.area = legend, grid, area
        self.labels: list[str] = []
        self.series: dict[str, list[float | None]] = {}
        self.skipped = 0
        self.hits: list[tuple[str, tuple[float, ...], str]] = []  # (shape, geometry, tooltip text)
        self._model: Any = None
        self._columns: tuple[str, list[str]] = ("", [])
        self._unsubscribe: Callable[[], None] | None = None
        self._tip: Any = None  # what the tooltip on screen is about
        self._pictures: dict[Any, tk.PhotoImage] = {}  # on the canvas now: Tk blanks an image nobody holds
        self._plot: tuple[float, float, float, float] = (0, 0, 0, 0)  # left, top, right and bottom of the axes
        self._drawn = (0, 0)
        self._changed_at = 0.0
        self._quick = False
        self._back = ""
        self._before: dict[Any, tk.PhotoImage] = {}
        self._tip_box: tuple[float, float, float, float] = (0, 0, 0, 0)
        self._job: str | None = None
        self._settle: str | None = None
        self._moving = False
        self.bind("<Configure>", lambda _event: self._resized(), add="+")
        self.bind("<Motion>", self._hover, add="+")
        self.bind("<Leave>", lambda _event: self._hide_tip(), add="+")
        self.bind("<Destroy>", self._destroyed, add="+")
        self._override: dict[str, str] | None = None
        look.follow(self, self.redraw)

    # -- data ------------------------------------------------------------------------------

    def set_data(self, labels: Sequence[Any], series: dict[str, Sequence[Any]]) -> None:
        """Show ``series`` (name -> one value per label)."""
        self._release_model()
        self._set(labels, series)

    def _set(self, labels: Sequence[Any], series: dict[str, Sequence[Any]]) -> None:
        self.skipped = 0
        self.labels = [str(label) for label in labels]
        self.series = {}
        for name, values in series.items():
            if len(values) != len(self.labels):
                raise ValueError(f"series {name!r} has {len(values)} values for {len(self.labels)} labels")
            self.series[str(name)] = [self._number(value) for value in values]
        if self.kind in ROUND and self.series:
            self.skipped += sum(1 for value in next(iter(self.series.values())) if value is not None and value < 0)
        if time.monotonic() - self._changed_at < SETTLE / 1000 and self._drawn != (0, 0):
            self._in_motion()
        self._changed_at = time.monotonic()
        self._soon()

    def _number(self, value: Any) -> float | None:
        if value is None or value == "":
            return None
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            self.skipped += 1
            return None
        if not math.isfinite(number) or abs(number) > 1e150:  # beyond what an axis can label
            self.skipped += 1
            return None
        return 0.0 if abs(number) < 1e-150 else number

    def bind_model(self, source: Any, x: str, y: str | Sequence[str]) -> None:
        """Chart column(s) ``y`` of a model (or a list of dicts) against the labels in column ``x``."""
        self._release_model()
        columns = [y] if isinstance(y, str) else list(y)
        if not columns:
            raise ValueError("y needs at least one column")
        model = _Rows(source) if isinstance(source, (list, tuple)) else source
        keys = getattr(model, "keys", None)
        if keys is not None and isinstance(keys, list) and keys:
            missing = [name for name in [x, *columns] if name not in keys]
            if missing:
                raise ValueError(f"the model has no column {missing[0]!r}; it has {', '.join(keys)}")
        self._model, self._columns = model, (x, columns)
        self._unsubscribe = model.subscribe(lambda _change: self._pull())
        self._pull()

    def _pull(self) -> None:
        if self._model is None:
            return
        label, columns = self._columns
        count = self._model.count()
        self._set(
            [self._model.value(index, label) for index in range(count)],
            {name: [self._model.value(index, name) for index in range(count)] for name in columns},
        )

    def _release_model(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
        self._unsubscribe, self._model = None, None

    def _destroyed(self, event: tk.Event) -> None:
        if event.widget is self:
            self._release_model()
            for job in (self._job, self._settle):
                if job is not None:
                    self.after_cancel(job)

    def apply_palette(self, palette: dict[str, str] | None) -> None:
        """Colours the designer chose for the preview; a running program gets them from its theme."""
        self._override = palette
        self.redraw()

    def use_design_size(self) -> None:
        """Draw text at the size the stored box assumes (the IDE's designer calls this on a HiDPI display)."""
        self.design_size = True
        self.redraw()

    def show_sample(self) -> None:
        """Fill the chart with made-up numbers (the designer uses it so an empty chart still looks like one)."""
        self.set_data(["A", "B", "C", "D", "E"], {"One": [3, 5, 4, 7, 6], "Two": [2, 3, 6, 4, 8]} if self.kind not in ROUND else {"Share": [30, 25, 20, 15, 10]})

    # -- drawing ---------------------------------------------------------------------------

    def _soon(self) -> None:
        if self._job is None:
            self._job = self.after_idle(self._run)

    def _run(self) -> None:
        self._job = None
        if self.winfo_exists():
            moving, self._moving = self._moving, False
            self.redraw(quick=moving)
            if moving:
                self._settle = self.after(SETTLE, self._settled)

    def _resized(self) -> None:
        """A chart that was drawn before is being dragged to a new size: draw it the quick way until that stops."""
        if self._drawn != (0, 0) and self._drawn != (self.winfo_width(), self.winfo_height()):
            self._in_motion()
        self._soon()

    def _in_motion(self) -> None:
        if self._settle is not None:
            self.after_cancel(self._settle)
            self._settle = None
        self._moving = True

    def _settled(self) -> None:
        self._settle = None
        if self.winfo_exists():
            self.redraw()

    def _stamp(self, key: Any, build: Callable[[], tk.PhotoImage], x: float, y: float, tags: str = "") -> None:
        """Put a picture on the canvas; one that was there before the redraw with the same ``key`` is used again."""
        found = self._before.pop(key, None) or self._pictures.get(key) or build()
        self._pictures[key] = found
        self.create_image(round(x), round(y), image=found, anchor="nw", tags=tags)

    def _photo(self, data: bytes) -> tk.PhotoImage:
        return tk.PhotoImage(master=self, data=data, format="png")

    def _palette(self) -> tuple[dict[str, str], tuple[str, ...]]:
        colours = look.colours(self, self._override)
        red, green, blue = (part >> 8 for part in self.winfo_rgb(colours["window"]))
        dark = (0.299 * red + 0.587 * green + 0.114 * blue) < 128
        return colours, SERIES_DARK if dark else SERIES_LIGHT

    def redraw(self, quick: bool = False) -> None:
        """Draw everything again. ``quick`` leaves the smooth edges out."""
        self.delete("all")
        self.hits = []
        self._tip = None
        self._quick = quick
        self._before, self._pictures = self._pictures, {}
        self._plot = (0, 0, 0, 0)
        try:
            self._draw_all()
        finally:
            self._before = {}

    def _draw_all(self) -> None:
        width, height = self.winfo_width(), self.winfo_height()
        colours, series_colours = self._palette()
        self._drawn = (width, height) if width > 1 else (0, 0)
        self._back = look.behind(self, self._override)
        self.configure(background=self._back)
        if width < 40 or height < 40:
            return
        pad = look.px(self, 12)
        top = pad
        font = look.font(self, factor=0.9)
        if self.title:
            item = self.create_text(pad, pad, text=self.title, anchor="nw", fill=colours["text"], font=look.font(self, factor=1.1, weight="bold"))
            top = self.bbox(item)[3] + pad
        names = list(self.series)
        if not names or not self.labels or (self.kind in ROUND and not any((v or 0) > 0 for v in self.series[names[0]])):
            self.create_text(width / 2, height / 2, text="No data", fill=colours["text_muted"], font=font)
            return
        entries = self._legend_entries(names, series_colours)
        bottom = height - pad
        if self.legend and entries and (len(entries) > 1 or self.kind in ROUND):
            bottom = self._draw_legend(entries, width, bottom, colours, font) - pad
        if self.skipped:
            note = self.create_text(width - pad, height - 2, text=f"{self.skipped} value(s) skipped", anchor="se", fill=colours["text_muted"], font=look.font(self, factor=0.8))
            bottom = min(bottom, self.bbox(note)[1] - 2)
        if self.kind in ROUND:
            self._draw_pie(width, top, bottom, colours, series_colours)
        else:
            self._draw_axes_chart(width, top, bottom, pad, colours, series_colours, names, font)

    def _legend_entries(self, names: list[str], series_colours: tuple[str, ...]) -> list[tuple[str, str]]:
        if self.kind in ROUND:
            return [(label, series_colours[index % len(series_colours)]) for index, label in enumerate(self.labels)]
        return [(name, series_colours[index % len(series_colours)]) for index, name in enumerate(names)]

    def _draw_legend(self, entries: list[tuple[str, str]], width: int, bottom: int, colours: dict[str, str], font: Any) -> int:
        """Rows of swatch and name along the bottom; returns the top of the legend."""
        pad, swatch = look.px(self, 12), look.px(self, 10)
        beside, apart = look.px(self, 6), look.px(self, 18)
        rows: list[list[tuple[str, str, int]]] = [[]]
        used = 0
        probe = self.create_text(0, 0, text="", font=font)
        for name, colour in entries:
            self.itemconfigure(probe, text=name)
            box = self.bbox(probe)
            size = (box[2] - box[0] if box else 0) + swatch + beside + apart
            if rows[-1] and used + size > width - 2 * pad:
                rows.append([])
                used = 0
            rows[-1].append((name, colour, size))
            used += size
        self.delete(probe)
        line = look.px(self, 20)
        y = bottom - line * len(rows)
        for row_number, row in enumerate(rows):
            x = (width - sum(size for *_, size in row) + apart) / 2
            centre = y + row_number * line + line / 2
            for name, colour, size in row:
                self._stamp(("dot", colour), lambda colour=colour: paint.disc(self, swatch, colour), x, centre - swatch / 2)
                self.create_text(x + swatch + beside, centre, text=name, anchor="w", fill=colours["text_muted"], font=font)
                x += size
        return y

    def _draw_pie(self, width: int, top: int, bottom: int, colours: dict[str, str], series_colours: tuple[str, ...]) -> None:
        values = [max(0.0, v or 0.0) for v in self.series[next(iter(self.series))]]
        total = sum(values)
        size = round(min(width - 2 * look.px(self, 12), bottom - top))
        if size < 20 or total <= 0:
            return
        left, up = round((width - size) / 2), round(top + (bottom - top - size) / 2)
        centre, hole = (left + size / 2, up + size / 2), size * 0.31 if self.kind == "donut" else 0.0
        start, wedges = 0.0, []
        for index, value in enumerate(values):
            if value <= 0:
                continue
            extent = 360.0 * value / total
            colour = series_colours[index % len(series_colours)]
            wedges.append((math.radians(start), math.radians(start + extent), paint.rgb(self, colour)))
            if self._quick:
                self._quick_wedge(left, up, size, 90 - start, extent, colour, hole)
            self.hits.append(("wedge", (*centre, size / 2, 90.0 - start, -extent, hole), f"{self.labels[index]}: {shown(value)} ({value / total:.0%})"))
            start += extent
        if not self._quick:
            self._stamp(("wheel", size, hole, tuple(wedges)), lambda: self._photo(wheel_png(size, hole, wedges, look.px(self, 2))), left, up, "wheel")
        elif hole:
            self.create_oval(centre[0] - hole, centre[1] - hole, centre[0] + hole, centre[1] + hole, fill=self._back, outline=self._back)
        if hole > look.px(self, 30):
            self.create_text(*centre, text=shown(total), fill=colours["text"], font=look.font(self, factor=1.5, weight="bold"), anchor="s", tags="total")
            self.create_text(centre[0], centre[1] + look.px(self, 2), text=next(iter(self.series)), fill=colours["text_muted"],
                             font=look.font(self, factor=0.9), anchor="n", width=hole * 1.7, justify="center")

    def _quick_wedge(self, left: float, up: float, size: float, start: float, extent: float, colour: str, hole: float) -> None:
        box = (left, up, left + size, up + size)
        if extent >= 359.99:
            self.create_oval(*box, fill=colour, outline=colour)
        else:
            self.create_arc(*box, start=start, extent=-extent, fill=colour, outline=self._back, width=look.px(self, 2), style="pieslice")

    def _draw_axes_chart(self, width: int, top: int, bottom: int, pad: int, colours: dict[str, str], series_colours: tuple[str, ...],
                         names: list[str], font: Any) -> None:
        values = [v for series in self.series.values() for v in series if v is not None]
        if not values:
            self.create_text(width / 2, (top + bottom) / 2, text="No data", fill=colours["text_muted"], font=font)
            return
        low, high = min(0.0, min(values)), max(0.0, max(values))
        ticks = nice_ticks(low, high)
        low, high = ticks[0], ticks[-1]
        probe = self.create_text(0, 0, text="", font=font)
        label_width = 0
        tick_texts = tick_labels(ticks)
        for text in tick_texts:
            self.itemconfigure(probe, text=text)
            label_width = max(label_width, self.bbox(probe)[2] - self.bbox(probe)[0])
        self.itemconfigure(probe, text="Ag")
        line = self.bbox(probe)[3] - self.bbox(probe)[1]
        self.delete(probe)
        left = round(pad + label_width + look.px(self, 10) + (line + 6 if self.y_label else 0))
        right = width - pad
        top += line // 2
        base = round(bottom - line - look.px(self, 8) - (line + 4 if self.x_label else 0))
        if right - left < 30 or base - top < 30:
            return
        span = high - low
        self._plot = (left, top, right, base)

        def y_at(value: float) -> float:
            return base - (value - low) / span * (base - top)

        for tick, text in zip(ticks, tick_texts):
            y = round(y_at(tick))
            if self.grid_lines and tick:
                self.create_line(left, y, right, y, fill=look.blend(self, self._back, colours["border"], 0.7), tags="grid")
            self.create_text(left - look.px(self, 10), y, text=text, anchor="e", fill=colours["text_muted"], font=font)
        zero = y_at(0.0)
        axis = look.blend(self, colours["border"], colours["text_muted"], 0.4)
        if self.y_label:
            self.create_text(pad + line / 2, (top + base) / 2, text=self.y_label, angle=90, fill=colours["text_muted"], font=font)
        if self.x_label:
            self.create_text((left + right) / 2, bottom, text=self.x_label, anchor="s", fill=colours["text_muted"], font=font)
        count = len(self.labels)
        slot = (right - left) / count
        widest = max(font.measure(label) for label in sorted(set(self.labels), key=len)[-8:])
        step = max(1, math.ceil((widest + look.px(self, 8)) / slot))
        for index, label in enumerate(self.labels):
            if index % step == 0:
                self.create_text(left + slot * (index + 0.5), base + look.px(self, 8), text=label, anchor="n", fill=colours["text_muted"], font=font)
        if self.kind == "bar":
            self._draw_bars(left, slot, y_at, series_colours)
            self.create_line(left, zero, right, zero, fill=axis, tags="axis")
        else:
            self.create_line(left, zero, right, zero, fill=axis, tags="axis")
            self._draw_lines(left, slot, right, top, base, y_at, series_colours)

    def _draw_bars(self, left: float, slot: float, y_at: Callable[[float], float], series_colours: tuple[str, ...]) -> None:
        """Bars with a rounded end, at most 40 design pixels wide and a little apart."""
        names, zero = list(self.series), round(y_at(0.0))
        gap = look.px(self, 2) if slot * 0.7 / len(names) >= look.px(self, 5) else 0
        each = max(1.0, min(slot * 0.7 / len(names), look.px(self, 40)))
        thick = max(1, int(each) - gap)
        radius = min(look.px(self, 4), thick / 2)
        for s_index, name in enumerate(names):
            colour = series_colours[s_index % len(series_colours)]
            for index, value in enumerate(self.series[name]):
                if value is None:
                    continue
                x0 = round(left + slot * (index + 0.5) - each * len(names) / 2 + each * s_index + gap / 2)
                y0, y1 = sorted((round(y_at(value)), zero))
                y1 = max(y1, y0 + 1)
                if self._quick or thick < 4 or y1 - y0 < 3:
                    self.create_rectangle(x0, y0, x0 + thick, y1, fill=colour, outline="", tags="bar")
                else:  # the end is a small picture and the rest a plain rectangle, so the height costs nothing
                    end = min(y1 - y0, math.ceil(radius) + 1)
                    up = value >= 0
                    cap = lambda c=colour, e=end, u=up: paint.box(self, thick, e, radius, c, corners="top" if u else "bottom")  # noqa: E731
                    self._stamp(("cap", colour, thick, end, up), cap, x0, y0 if up else y1 - end, "bar")
                    if y1 - y0 > end:
                        self.create_rectangle(x0, y0 + end if up else y0, x0 + thick, y1 if up else y1 - end, fill=colour, outline="", tags="bar")
                self.hits.append(("box", (x0, y0, x0 + thick, y1), f"{name}, {self.labels[index]}: {shown(value)}"))

    def _draw_lines(self, left: float, slot: float, right: float, top: float, base: float, y_at: Callable[[float], float],
                    series_colours: tuple[str, ...]) -> None:
        """Two pixel lines over a fading area. Points are marked when they are not too close to each other."""
        margin = look.px(self, 8)  # around the plot: a point on its edge is not cut off
        x0, y0 = round(left) - margin, round(top) - margin
        wide, high = round(right) + margin - x0, round(base) + margin - y0
        zero = y_at(0.0)
        dots = slot >= look.px(self, 18) and not self._quick
        layers = []
        for s_index, name in enumerate(self.series):
            colour = series_colours[s_index % len(series_colours)]
            runs: list[list[tuple[float, float]]] = [[]]
            for index, value in enumerate(self.series[name]):
                if value is None:
                    runs.append([])
                    continue
                x, y = left + slot * (index + 0.5), y_at(value)
                runs[-1].append((x, y))
                self.hits.append(("point", (x, y), f"{name}, {self.labels[index]}: {shown(value)}"))
            layers.append((colour, [run for run in runs if run]))
        inside = {id(run): [(round(x - x0, 1), round(y - y0, 1)) for x, y in run] for _colour, runs in layers for run in runs}
        shaded = len(layers) == 1 if self.area is None else self.area
        fade = 0.22 if len(layers) == 1 else 0.12
        for colour, runs in layers if shaded else ():
            long = [inside[id(run)] for run in runs if len(run) > 1]
            if long and not self._quick:
                key = ("area", colour, wide, high, tuple(map(tuple, long)))
                self._stamp(key, lambda c=colour, r=long: self._photo(area_png(wide, high, r, zero - y0, paint.rgb(self, c), fade)), x0, y0, "area")
        length = sum(math.dist(a, b) for _colour, runs in layers for run in runs for a, b in zip(run, run[1:]))
        plain = self._quick or slot < 2 or length > look.px(self, self.SMOOTH_LENGTH)
        if not plain:
            lines = [(inside[id(run)], look.px(self, 2), colour) for colour, runs in layers for run in runs]
            key = ("lines", wide, high, tuple((tuple(points), colour) for points, _thick, colour in lines))
            self._stamp(key, lambda: self._photo(paint.strokes_png(self, wide, high, lines)), x0, y0, "line")
        for colour, runs in layers:
            for run in runs:
                if plain and len(run) > 1:
                    self.create_line(*[part for point in run for part in point], fill=colour, width=look.px(self, 2), joinstyle="round", tags="line")
                for x, y in run if dots or len(run) == 1 else ():
                    self._dot(x, y, colour)

    def _dot(self, x: float, y: float, colour: str, size: int = 9, tags: str = "dot") -> None:
        """A point with a rim in the colour of the background."""
        across = look.px(self, size) | 1
        rim = look.px(self, 3) / 2
        self._stamp(("dot", colour, across, self._back), lambda: paint.disc(self, across, colour, self._back, rim), x - across / 2, y - across / 2, tags)

    # -- hover -----------------------------------------------------------------------------

    def tooltip_at(self, x: float, y: float) -> str | None:
        """The text for the point, bar or wedge under (x, y), if any."""
        best: tuple[float, str] | None = None
        for shape, geometry, text in self.hits:
            if shape == "point":
                distance = math.hypot(geometry[0] - x, geometry[1] - y)
                if distance <= look.px(self, 12) and (best is None or distance < best[0]):
                    best = (distance, text)
            elif shape == "box":
                if geometry[0] <= x <= geometry[2] and geometry[1] <= y <= geometry[3]:
                    return text
            else:
                cx, cy, radius, start, extent, hole = geometry
                if hole <= math.hypot(x - cx, y - cy) <= radius:
                    angle = math.degrees(math.atan2(cy - y, x - cx)) % 360
                    if (start - angle) % 360 <= -extent:
                        return text
        return best[1] if best else None

    def values_at(self, x: float, y: float) -> tuple[str, list[tuple[str, float, str]]] | None:
        """What the tooltip shows at (x, y): the label, and ``(series, value, colour)`` for each value there. None
        outside the axes, on an empty label and away from the wedges."""
        spot = self._spot(x, y)
        return None if spot is None else self._values(spot)

    def _spot(self, x: float, y: float) -> int | None:
        """The index of the label under (x, y)."""
        if self.kind in ROUND:
            text = self.tooltip_at(x, y)
            return next((self._wedge_index(number) for number, hit in enumerate(self.hits) if hit[2] == text), None) if text else None
        left, top, right, base = self._plot
        if not self.labels or right <= left or not (left <= x < right and top <= y <= base):
            return None
        index = min(len(self.labels) - 1, int((x - left) / (right - left) * len(self.labels)))
        return index if any(values[index] is not None for values in self.series.values()) else None

    def _wedge_index(self, number: int) -> int:
        """The label of the wedge that was drawn as this one: a value of zero has no wedge."""
        values = next(iter(self.series.values()))
        return [index for index, value in enumerate(values) if (value or 0) > 0][number]

    def _values(self, index: int) -> tuple[str, list[tuple[str, float, str]]]:
        shades = self._palette()[1]
        if self.kind in ROUND:
            name, values = next(iter(self.series.items()))
            return self.labels[index], [(name, values[index] or 0.0, shades[index % len(shades)])]
        found = [(name, values[index], shades[number % len(shades)]) for number, (name, values) in enumerate(self.series.items())]
        return self.labels[index], [(name, value, shade) for name, value, shade in found if value is not None]

    def _hover(self, event: tk.Event) -> None:
        spot = self._spot(event.x, event.y)
        if spot is None:
            self._hide_tip()
            return
        if spot != self._tip:
            self._hide_tip()
            self._mark(spot)
            self._tip = spot
            self._draw_tip(spot)
        self._move_tip(event.x, event.y)

    def _mark(self, index: int) -> None:
        """Point out the label the tooltip is about: a line through the points, or a band behind the bars."""
        if self.kind in ROUND:
            return
        colours, shades = self._palette()
        left, top, right, base = self._plot
        slot = (right - left) / len(self.labels)
        if self.kind == "bar":
            band = look.blend(self, self._back, colours["text"], 0.05)
            self.tag_lower(self.create_rectangle(round(left + slot * index), top, round(left + slot * (index + 1)), base, fill=band, outline="", tags="mark"))
            return
        x = left + slot * (index + 0.5)
        guide = self.create_line(round(x), top, round(x), base, fill=look.blend(self, colours["border"], colours["text_muted"], 0.4), tags="mark")
        self.tag_lower(guide)
        points = [(hit[1], hit[2]) for hit in self.hits if hit[0] == "point" and abs(hit[1][0] - x) < 0.01]
        names = [name for name, values in self.series.items() if values[index] is not None]
        for (point, _text), name in zip(points, names):
            self._dot(*point, shades[list(self.series).index(name) % len(shades)], 13, "mark")

    def _draw_tip(self, index: int) -> None:
        """A small card with the label, and a dot, name and value for each series."""
        label, values = self._values(index)
        colours = look.colours(self, self._override)
        px = lambda value: look.px(self, value)  # noqa: E731
        plain, bold = look.font(self, factor=0.9), look.font(self, factor=0.9, weight="bold")
        # Laid out around (0, 0): text first, as its size decides that of the card.
        pad, line, dot = px(10), self._line_height(plain) + px(4), px(8)
        self.create_text(pad, pad, text=label, anchor="nw", fill=colours["text"], font=bold, tags=("tip", "tiptext"))
        rows = []
        total = sum(v or 0 for v in next(iter(self.series.values())) if (v or 0) > 0) if self.kind in ROUND else 0
        for number, (name, value, colour) in enumerate(values):
            y = pad + line * (number + 1) + line / 2
            self.create_text(pad + dot + px(6), y, text=name, anchor="w", fill=colours["text_muted"], font=plain, tags=("tip", "tiptext", "tipname"))
            text = f"{shown(value)} ({value / total:.0%})" if total else shown(value)
            rows.append((self.create_text(0, y, text=text, anchor="e", fill=colours["text"], font=bold, tags=("tip", "tiptext")), y, colour))
        names, title = self.bbox("tipname"), self.bbox(self.find_withtag("tiptext")[0])
        right = max(names[2] + px(18) + max(self.bbox(item)[2] - self.bbox(item)[0] for item, _y, _c in rows), title[2])
        for item, y, colour in rows:
            self.coords(item, right, y)
            self._stamp(("tipdot", colour), lambda c=colour: paint.disc(self, dot, c), pad, y - dot / 2, "tip")
        wide, high = right + pad, pad * 2 + line * (len(rows) + 1) - px(4)
        shadow = px(8)
        drop = paint.shadow_pad(shadow)
        card = paint.box(self, wide, high, px(8), colours["surface"], colours["border"], px(1), shadow, 0.16)
        self._pictures["card"] = card
        back = self.create_image(-drop, -drop, image=card, anchor="nw", tags="tip")
        self.tag_lower(back, "tiptext")
        self._tip_box = (0.0, 0.0, wide, high)

    def _line_height(self, font: Any) -> int:
        return int(font.metrics("linespace"))

    def _move_tip(self, x: float, y: float) -> None:
        """Beside the pointer, on the side with room, and inside the chart."""
        left, top, wide, high = self._tip_box
        gap = look.px(self, 14)
        to_x = x + gap if x + gap + wide <= self.winfo_width() - 4 else x - gap - wide
        to_x, to_y = round(max(4, min(to_x, self.winfo_width() - wide - 4))), round(max(4, min(y - high / 2, self.winfo_height() - high - 4)))
        self.move("tip", to_x - left, to_y - top)
        self._tip_box = (to_x, to_y, wide, high)

    def _hide_tip(self) -> None:
        self.delete("tip", "mark")
        self._tip = None
