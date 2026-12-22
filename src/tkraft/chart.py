"""Chart: line, bar and pie charts drawn on a Canvas. Standard library only.

    chart = Chart(parent, kind="bar", title="Sales", x_label="Month", y_label="Units")
    chart.set_data(["Jan", "Feb", "Mar"], {"North": [4, 6, 5], "South": [3, 2, 7]})
    chart.bind_model(self.orders.model, x="month", y=["north", "south"])    # a batch 7 model or a list of dicts

The chart redraws when it is resized, when its model changes and when the theme goes light or dark.
Hover a point, bar or wedge for its value. A value that is empty or not a number leaves a gap (line) or is
left out (bar, pie). Those that are not numbers are counted in ``chart.skipped``, empty ones are not; a pie
leaves out and counts negative values too.
"""

from __future__ import annotations

import math
import tkinter as tk
from collections.abc import Callable, Sequence
from typing import Any

from . import look as look

KINDS = ("line", "bar", "pie")
# Categorical colours: the first row reads on a light surface, the second on a dark one.
SERIES_LIGHT = ("#2a6fdb", "#e8710a", "#188038", "#a142f4", "#d93025", "#00838f", "#9e7700", "#5f6368")
SERIES_DARK = ("#7cacf8", "#ffa94d", "#6fcf8d", "#c58af9", "#f28b82", "#4dd0e1", "#e6c84a", "#bdc1c6")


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
    def __init__(self, master: tk.Misc, kind: str = "line", title: str = "", x_label: str = "", y_label: str = "",
                 legend: bool = True, grid: bool = True, **options: Any) -> None:
        if kind not in KINDS:
            raise ValueError(f"unknown chart kind {kind!r}: choose line, bar or pie")
        options.setdefault("highlightthickness", 0)
        options.setdefault("borderwidth", 0)
        super().__init__(master, **options)
        self.kind, self.title, self.x_label, self.y_label = kind, title, x_label, y_label
        self.legend, self.grid_lines = legend, grid
        self.labels: list[str] = []
        self.series: dict[str, list[float | None]] = {}
        self.skipped = 0
        self.hits: list[tuple[str, tuple[float, ...], str]] = []  # (shape, geometry, tooltip text)
        self._model: Any = None
        self._columns: tuple[str, list[str]] = ("", [])
        self._unsubscribe: Callable[[], None] | None = None
        self._tip: tuple[int, int] | None = None
        self._job: str | None = None
        self.bind("<Configure>", lambda _event: self._soon(), add="+")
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
        if self.kind == "pie" and self.series:
            self.skipped += sum(1 for value in next(iter(self.series.values())) if value is not None and value < 0)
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
            if self._job is not None:
                self.after_cancel(self._job)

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
        self.set_data(["A", "B", "C", "D", "E"], {"One": [3, 5, 4, 7, 6], "Two": [2, 3, 6, 4, 8]} if self.kind != "pie" else {"Share": [30, 25, 20, 15, 10]})

    # -- drawing ---------------------------------------------------------------------------

    def _soon(self) -> None:
        if self._job is None:
            self._job = self.after_idle(self._run)

    def _run(self) -> None:
        self._job = None
        if self.winfo_exists():
            self.redraw()

    def _palette(self) -> tuple[dict[str, str], tuple[str, ...]]:
        colours = look.colours(self, self._override)
        red, green, blue = (part >> 8 for part in self.winfo_rgb(colours["window"]))
        dark = (0.299 * red + 0.587 * green + 0.114 * blue) < 128
        return colours, SERIES_DARK if dark else SERIES_LIGHT

    def redraw(self) -> None:
        self.delete("all")
        self.hits = []
        self._tip = None
        width, height = self.winfo_width(), self.winfo_height()
        colours, series_colours = self._palette()
        self.configure(background=colours["window"])
        if width < 40 or height < 40:
            return
        pad = look.px(self, 10)
        top = pad
        font = look.font(self, factor=0.9)
        if self.title:
            item = self.create_text(width / 2, pad, text=self.title, anchor="n", fill=colours["text"], font=look.font(self, factor=1.1, weight="bold"))
            top = self.bbox(item)[3] + pad
        names = list(self.series)
        if not names or not self.labels or (self.kind == "pie" and not any((v or 0) > 0 for v in self.series[names[0]])):
            self.create_text(width / 2, height / 2, text="No data", fill=colours["text_muted"], font=font)
            return
        entries = self._legend_entries(names, series_colours)
        bottom = height - pad
        if self.legend and entries:
            bottom = self._draw_legend(entries, width, bottom, colours, font) - pad
        if self.skipped:
            note = self.create_text(width - pad, height - 2, text=f"{self.skipped} value(s) skipped", anchor="se", fill=colours["text_muted"], font=look.font(self, factor=0.8))
            bottom = min(bottom, self.bbox(note)[1] - 2)
        if self.kind == "pie":
            self._draw_pie(width, top, bottom, colours, series_colours)
        else:
            self._draw_axes_chart(width, top, bottom, pad, colours, series_colours, names, font)

    def _legend_entries(self, names: list[str], series_colours: tuple[str, ...]) -> list[tuple[str, str]]:
        if self.kind == "pie":
            return [(label, series_colours[index % len(series_colours)]) for index, label in enumerate(self.labels)]
        return [(name, series_colours[index % len(series_colours)]) for index, name in enumerate(names)]

    def _draw_legend(self, entries: list[tuple[str, str]], width: int, bottom: int, colours: dict[str, str], font: Any) -> int:
        """Rows of swatch and name along the bottom; returns the top of the legend."""
        pad, swatch = look.px(self, 10), look.px(self, 10)
        rows: list[list[tuple[str, str, int]]] = [[]]
        used = 0
        probe = self.create_text(0, 0, text="", font=font)
        for name, colour in entries:
            self.itemconfigure(probe, text=name)
            box = self.bbox(probe)
            size = (box[2] - box[0]) + swatch + 18 if box else swatch + 18
            if rows[-1] and used + size > width - 2 * pad:
                rows.append([])
                used = 0
            rows[-1].append((name, colour, size))
            used += size
        self.delete(probe)
        line = look.px(self, 18)
        y = bottom - line * len(rows)
        for row_number, row in enumerate(rows):
            x = (width - sum(size for *_, size in row)) / 2
            centre = y + row_number * line + line / 2
            for name, colour, size in row:
                self.create_rectangle(x, centre - swatch / 2, x + swatch, centre + swatch / 2, fill=colour, outline=colour)
                self.create_text(x + swatch + 5, centre, text=name, anchor="w", fill=colours["text"], font=font)
                x += size
        return y

    def _draw_pie(self, width: int, top: int, bottom: int, colours: dict[str, str], series_colours: tuple[str, ...]) -> None:
        values = [max(0.0, v or 0.0) for v in self.series[next(iter(self.series))]]
        total = sum(values)
        size = min(width - 2 * look.px(self, 10), bottom - top)
        if size < 20 or total <= 0:
            return
        left, up = (width - size) / 2, top + (bottom - top - size) / 2
        start = 90.0
        centre = (left + size / 2, up + size / 2)
        for index, value in enumerate(values):
            if value <= 0:
                continue
            extent = 360.0 * value / total
            colour = series_colours[index % len(series_colours)]
            if extent >= 359.99:
                self.create_oval(left, up, left + size, up + size, fill=colour, outline=colours["window"], width=look.px(self, 2))
            else:
                self.create_arc(left, up, left + size, up + size, start=start, extent=-extent, fill=colour, outline=colours["window"], width=look.px(self, 2), style="pieslice")
            self.hits.append(("wedge", (*centre, size / 2, start, -extent), f"{self.labels[index]}: {shown(value)} ({value / total:.0%})"))
            start -= extent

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
        left = pad + label_width + look.px(self, 8) + (line + 4 if self.y_label else 0)
        right = width - pad
        base = bottom - line - look.px(self, 6) - (line + 2 if self.x_label else 0)
        if right - left < 30 or base - top < 30:
            return
        span = high - low

        def y_at(value: float) -> float:
            return base - (value - low) / span * (base - top)

        for tick, text in zip(ticks, tick_texts):
            y = y_at(tick)
            if self.grid_lines:
                self.create_line(left, y, right, y, fill=colours["border"], dash=(look.px(self, 2), look.px(self, 3)) if tick else ())
            self.create_text(left - look.px(self, 6), y, text=text, anchor="e", fill=colours["text_muted"], font=font)
        zero = y_at(0.0)
        self.create_line(left, top, left, base, fill=colours["text_muted"])
        self.create_line(left, zero, right, zero, fill=colours["text_muted"])
        if self.y_label:
            self.create_text(pad, (top + base) / 2, text=self.y_label, angle=90, fill=colours["text"], font=font)
        if self.x_label:
            self.create_text((left + right) / 2, bottom, text=self.x_label, anchor="s", fill=colours["text"], font=font)
        count = len(self.labels)
        slot = (right - left) / count
        widest = max(font.measure(label) for label in sorted(set(self.labels), key=len)[-8:])
        step = max(1, math.ceil((widest + look.px(self, 8)) / slot))
        for index, label in enumerate(self.labels):
            if index % step == 0:
                self.create_text(left + slot * (index + 0.5), base + look.px(self, 4), text=label, anchor="n", fill=colours["text_muted"], font=font)
        if self.kind == "bar":
            group = slot * 0.7
            each = group / len(names)
            for s_index, name in enumerate(names):
                colour = series_colours[s_index % len(series_colours)]
                for index, value in enumerate(self.series[name]):
                    if value is None:
                        continue
                    x0 = left + slot * index + (slot - group) / 2 + each * s_index
                    y0, y1 = sorted((y_at(value), zero))
                    self.create_rectangle(x0, y0, x0 + each - 1, max(y1, y0 + 1), fill=colour, outline=colour)
                    self.hits.append(("box", (x0, y0, x0 + each - 1, max(y1, y0 + 1)), f"{name}, {self.labels[index]}: {shown(value)}"))
        else:
            for s_index, name in enumerate(names):
                colour = series_colours[s_index % len(series_colours)]
                run: list[float] = []
                for index, value in enumerate(self.series[name] + [None]):
                    if value is None:
                        if len(run) >= 4:
                            self.create_line(*run, fill=colour, width=look.px(self, 2), joinstyle="round", capstyle="round")
                        run = []
                        continue
                    x, y = left + slot * (index + 0.5), y_at(value)
                    run += [x, y]
                    dot = look.px(self, 3)
                    self.create_oval(x - dot, y - dot, x + dot, y + dot, fill=colour, outline=colours["window"])
                    self.hits.append(("point", (x, y), f"{name}, {self.labels[index]}: {shown(value)}"))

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
                cx, cy, radius, start, extent = geometry
                if math.hypot(x - cx, y - cy) <= radius:
                    angle = math.degrees(math.atan2(cy - y, x - cx)) % 360
                    if (start - angle) % 360 <= -extent:
                        return text
        return best[1] if best else None

    def _hover(self, event: tk.Event) -> None:
        text = self.tooltip_at(event.x, event.y)
        self._hide_tip()
        if text is None:
            return
        colours = look.colours(self)
        item = self.create_text(0, 0, text=text, anchor="nw", fill=colours["text"], font=look.font(self, factor=0.9), tags="tip")
        x0, y0, x1, y1 = self.bbox(item)
        shift_x = min(event.x + 14, max(2, self.winfo_width() - (x1 - x0) - 8))
        shift_y = min(event.y + 16, max(2, self.winfo_height() - (y1 - y0) - 8))
        self.move(item, shift_x - x0 + 4, shift_y - y0 + 2)
        x0, y0, x1, y1 = self.bbox(item)
        box = self.create_rectangle(x0 - 4, y0 - 2, x1 + 4, y1 + 2, fill=colours["surface"], outline=colours["border"], tags="tip")
        self.tag_lower(box, item)
        self._tip = (event.x, event.y)

    def _hide_tip(self) -> None:
        self.delete("tip")
        self._tip = None
