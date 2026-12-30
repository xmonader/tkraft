"""Chart: lines, bars, areas, points, candles, wheels and more, drawn on a Canvas. Standard library only.

    chart = Chart(parent, kind="bar", title="Sales", x_label="Month", y_label="Units")
    chart.set_data(["Jan", "Feb", "Mar"], {"North": [4, 6, 5], "South": [3, 2, 7]})
    chart.bind_model(self.orders.model, x="month", y=["north", "south"])    # a batch 7 model or a list of dicts

    chart = Chart(parent, kind="combo", y2_label="Percent", zoom=True, overview=True)
    chart.set_data(days, {"Orders": orders, "Returned": Series(share, kind="line", axis="right", colour="danger")})
    chart.set_axis("y", minimum=0, format=lambda value: f"${value:,.0f}")
    chart.add_reference(500, "Goal")
    chart.append(today, {"Orders": 412, "Returned": 3.1}, keep=90)
    chart.to_svg("orders.svg")

The kinds, and what they take:

``line``, ``bar``, ``area``, ``combo``  one value per label for each series; areas pile up, a combo mixes bars and lines
``stacked``, ``stacked100``             bars on top of each other, as they are or as shares of 100 percent
``hbar``                                horizontal bars; ``stacked=True`` or ``stacked="share"`` piles them up
``scatter``                             numbers or times as labels, or ``Series(values, x=..., sizes=...)`` for each series
``candlestick``                         ``(open, high, low, close)`` as each value
``histogram``                           raw numbers in each series, no labels (None); ``bins`` is a count or a list of limits
``boxplot``                             raw numbers in each series, no labels (None); a box for each series from the lower to
                                        the upper quartile with a line at the median. Quartiles are interpolated linearly
                                        between the two nearest values (``statistics.quantiles(method="inclusive")``).
                                        Whiskers end at the farthest value within 1.5 times the interquartile range of the box,
                                        and values beyond them are drawn as points. ``on_click`` gets the position and value of
                                        an outlier, and -1 and the median for a box. A logarithmic axis summarises the values
                                        above zero
``heatmap``                             a row of cells for each series, coloured by value
``radar``                               three labels or more, a closed line for each series
``pie``, ``donut``                      the values of the first series, a wedge for each label
``funnel``                              the values of the first series, a centred bar for each label from the top down, as wide
                                        as the value; values below zero are left out and counted
``waterfall``                           the changes in the first series, each bar starting where the one before ended; an
                                        increase is solid and a decrease hollow. The value ``"total"`` draws the sum so far from
                                        zero, and ``("total", 500)`` a total at that level, such as an opening balance. After
                                        ``append`` with ``keep`` the sum starts at the oldest value that is kept

A series is a list of values, or a ``Series`` with options of its own. The chart redraws when it is resized, when its data
or model changes and when the theme goes light or dark. While that happens many times a second it is drawn the quick
way, and smoothly once it stops. The area under the line of a single series is shaded; ``area=True`` does it for several,
``area=False`` for none. A value that is empty or not a number leaves a gap (line) or is left out. Those that are not numbers are
counted in ``chart.skipped``, empty ones are not; what a pie, a funnel or a logarithmic axis cannot show is counted too.

Hover the chart for its values. ``zoom=True`` lets the reader zoom and pan with the mouse and the keyboard, and
``overview=True`` adds a strip below with all of the data; ``chart_input`` lists the gestures and keys.
"""

from __future__ import annotations

import math
import os
import time
import tkinter as tk
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, tzinfo
from pathlib import Path as FilePath
from typing import Any

from . import chart_svg as chart_svg
from . import look as look
from .chart_data import Series, Summary, Track, bin_edges, check_bins, count_in_bins, stack, summarize
from .chart_input import ChartInput
from .chart_kinds import STEPS, BoxPlot, Funnel, Waterfall, add_up, is_total, step_look
from .chart_paint import Painter, area_png, wheel_png
from .chart_plot import Heat, Plane
from .chart_round import Pie, Radar
from .chart_scale import Axis, from_seconds, nice_ticks, seconds_in, shown, tick_labels, time_text, to_seconds
from .chart_scene import Block, Disc, Sheet, Text

KINDS = ("line", "bar", "stacked", "stacked100", "hbar", "area", "scatter", "combo", "candlestick", "histogram", "radar", "heatmap", "pie", "donut", "funnel", "waterfall", "boxplot")
RAW = ("histogram", "boxplot")  # kinds that take raw numbers in each series, without labels
ROUND = ("pie", "donut")
BY_LABEL = (*ROUND, "funnel")  # one series, and a legend entry for each label
SCALES = ("category", "number", "time")
STACKABLE = ("bar", "hbar", "area", "combo", "stacked", "stacked100")
TWO_SIDED = ("line", "bar", "stacked", "stacked100", "area", "combo", "candlestick")  # kinds that can have a second value axis
MIXED = {"line": ("line", "bar", "area", "point"), "bar": ("line", "bar", "area", "point"), "combo": ("line", "bar", "area", "point"),
         "stacked": ("line", "bar", "point"), "stacked100": ("line", "bar", "point"), "area": ("line", "area", "point"), "scatter": ("line", "point"),
         "candlestick": ("line",)}
DEFAULT_MARK = {"line": "line", "area": "area", "scatter": "point", "candlestick": "candle", "radar": "line", "heatmap": "cell", "boxplot": "box"}
NO_LOG = ("stacked", "stacked100", "radar", "heatmap", "pie", "donut", "funnel", "waterfall")
SETTLE = 160  # milliseconds without a new size or new data before the smooth drawing
KEEP: Any = object()  # the default of ``set_axis``: leave the setting as it is
# Categorical colours, the same hues for a light and for a dark background, each with a contrast of 3 to 1 or more against
# it. The order matters: colours that follow each other stay apart for colour-blind readers too.
SERIES_LIGHT = ("#257de0", "#d95f1e", "#00968a", "#ba7c00", "#e04f97", "#008a17", "#6a4ce2", "#ec4647")
SERIES_DARK = ("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263")


@dataclass(eq=False)
class Reference:
    """A line at ``low``, or a band from ``low`` to ``high``. ``Chart.add_reference`` and ``add_band`` return one."""

    axis: str
    low: Any
    high: Any
    label: str
    colour: str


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


class Chart(ChartInput):
    """A chart of one of the ``KINDS``. See the module text."""

    default_size = (380, 265)
    SMOOTH_LENGTH = Painter.SMOOTH_LENGTH

    def __init__(self, master: tk.Misc, kind: str = "line", title: str = "", x_label: str = "", y_label: str = "",
                 legend: bool = True, grid: bool = True, area: bool | None = None, *, stacked: bool | str | None = None, x_scale: str | None = None,
                 y2_label: str = "", bins: int | Sequence[float] | None = None, zoom: bool = False, overview: bool = False,
                 on_click: Callable[[str, int, Any], Any] | None = None, on_zoom: Callable[[Any, Any], Any] | None = None, **options: Any) -> None:
        self._kind = self._check_kind(kind)
        if stacked not in (None, True, False, "share"):
            raise ValueError(f"stacked must be True, False or 'share', not {stacked!r}")
        if stacked and kind not in STACKABLE:
            raise ValueError(f"stacked is for bars and areas, not for the kind {kind!r}")
        if x_scale is not None and x_scale not in SCALES:
            raise ValueError(f"x_scale must be one of {', '.join(SCALES)}, not {x_scale!r}")
        if overview and kind in (*BY_LABEL, "radar", "hbar", "heatmap", "waterfall", "boxplot"):
            raise ValueError(f"overview needs values along the bottom, which the kind {kind!r} does not have")
        check_bins(bins)
        self.title, self.x_label, self.y_label, self.y2_label = title, x_label, y_label, y2_label
        self.legend, self.grid_lines, self.area = legend, grid, area
        self.stacked, self.x_scale, self.bins = stacked, x_scale, bins
        self.zoom, self.overview, self.on_click, self.on_zoom = zoom, overview, on_click, on_zoom
        self.axes = {"x": Axis(), "y": Axis(), "y2": Axis()}
        self.view: tuple[float, float] | None = None  # the part of the label axis on screen, None for all of it
        self.view_y: tuple[float, float] | None = None
        self.hidden: set[str] = set()
        self.series: dict[str, list[Any]] = {}
        self.skipped = 0
        self.scale = "category"
        self.zone: tzinfo | None = None
        self.count = 0
        self.tracks: list[Track] = []  # the series that are shown, as they are drawn
        self.edges: list[float] | None = None  # the limits of the bins of a histogram
        self.summaries: dict[str, Summary] = {}  # what a box plot shows of each series
        self.spacing = 1.0  # the smallest distance between two positions
        self._labels: list[Any] | None = []
        self._given: list[Any] | None = []  # the same labels, also while a histogram has no use for them
        self._limits: dict[str, Any] = {}  # the ends of the label axis the way they were given
        self._specs: dict[str, Series] = {}
        self._all: list[Track] = []
        self._full: tuple[float, float] | None = None
        self._stale = True
        self._references: list[Reference] = []
        self._model: Any = None
        self._columns: tuple[str, list[str], dict[str, dict[str, Any]]] = ("", [], {})
        self._unsubscribe: Callable[[], None] | None = None
        self._plot: Any = None
        self._sheet: Sheet | None = None
        self._entries: list[tuple[str, tuple[float, float, float, float]]] = []
        self._drawn = (0, 0)
        self._changed_at = -1.0
        self._hurried = False  # whether the last change came soon after the one before
        self._settle: str | None = None
        self._moving = False
        focus = options.get("takefocus")
        super().__init__(master, **options)
        self._painter = Painter(self)
        if focus is not None:
            tk.Canvas.configure(self, takefocus=focus)
        self._init_input()
        self.listen("<Configure>", lambda _event: self._resized())
        self.listen("<Destroy>", self._destroyed)

    @staticmethod
    def _check_kind(kind: Any) -> str:
        if kind not in KINDS:
            raise ValueError(f"unknown chart kind {kind!r}: choose {', '.join(KINDS[:-1])} or {KINDS[-1]}")
        return str(kind)

    @property
    def kind(self) -> str:
        """What the chart draws. After a change the data is read again as the new kind, from what was handed over at first."""
        return self._kind

    @kind.setter
    def kind(self, kind: str) -> None:
        before, self._kind = self._kind, self._check_kind(kind)
        if kind == before:
            return
        try:
            if self._adds_up() and (self.axes["y"].log or self.axes["y2"].log):
                raise ValueError(f"log cannot be used with the kind {kind!r}: its parts add up from zero")
            if self._specs:
                self._set(self._given, self._specs)
        except ValueError:
            self._kind = before
            raise
        self.view = self.view_y = None
        self._soon()

    # -- data ------------------------------------------------------------------------------

    def set_data(self, labels: Sequence[Any] | None, series: Mapping[str, Sequence[Any] | Series]) -> None:
        """Show ``series`` (name -> one value per label, or a ``Series``). ``labels`` is None for a histogram and when each
        series has positions of its own."""
        self._set(labels, series)
        self._release_model()
        self.view = self.view_y = None

    def _set(self, labels: Sequence[Any] | None, series: Mapping[str, Sequence[Any] | Series]) -> None:
        """Read everything first, so that an error leaves the chart as it was."""
        reader = _Reader(self, None if labels is None else list(labels), series)
        self._labels, self._given, self._specs, self._all = reader.labels, reader.given, reader.specs, reader.tracks
        self.scale, self.zone, self.count, self.skipped = reader.scale, reader.zone, reader.count, reader.skipped
        self.series = reader.series
        if self.scale == "time":  # a limit without a time zone is in that of the data
            for name, value in self._limits.items():
                setattr(self.axes["x"], name, seconds_in(value, self.zone))
        names = set(map(str, self._labels or ())) if self.kind in BY_LABEL else set(self.series)
        self.hidden &= names
        self._data_changed()

    def _data_changed(self) -> None:
        self._stale = True
        now = time.monotonic()
        soon = self._changed_at >= 0 and now - self._changed_at < SETTLE / 1000
        if soon and self._hurried and self._drawn != (0, 0):  # the second change is no stream yet, the third is
            self._in_motion()
        self._hurried, self._changed_at = soon, now
        self._soon()

    def bind_model(self, source: Any, x: str | None, y: str | Sequence[str], options: Mapping[str, Mapping[str, Any]] | None = None) -> None:
        """Chart column(s) ``y`` of a model (or a list of dicts) against the labels in column ``x``. ``options`` holds the
        ``Series`` options of columns, such as ``{"rate": {"kind": "line", "axis": "right"}}``. A candlestick takes the four
        columns open, high, low and close and makes one series of them, and a histogram has no ``x`` (None)."""
        columns = [y] if isinstance(y, str) else list(y)
        if not columns:
            raise ValueError("y needs at least one column")
        if self.kind == "candlestick" and len(columns) != 4:
            raise ValueError(f"y of a candlestick must be the columns open, high, low and close, not {columns!r}")
        if x is None and self.kind not in RAW:
            raise ValueError(f"x must name a column for the kind {self.kind!r}")
        chosen = {name: dict(each) for name, each in (options or {}).items()}
        unknown = [name for name in chosen if name not in columns]
        if unknown:
            raise ValueError(f"options name {unknown[0]!r}, which is not one of the columns {', '.join(columns)}")
        model = _Rows(source) if isinstance(source, (list, tuple)) else source
        keys = getattr(model, "keys", None)
        if keys is not None and isinstance(keys, list) and keys:
            missing = [name for name in [*([x] if x is not None else []), *columns] if name not in keys]
            if missing:
                raise ValueError(f"the model has no column {missing[0]!r}; it has {', '.join(keys)}")
        before = self._model, self._columns, self.view
        self._model, self._columns, self.view = model, (x or "", columns, chosen), None
        try:
            self._pull()
        except ValueError:
            self._model, self._columns, self.view = before
            raise
        self._release_model()
        self.view_y = None
        self._model, self._unsubscribe = model, model.subscribe(lambda _change: self._pull())

    def _pull(self) -> None:
        if self._model is None:
            return
        label, columns, options = self._columns
        rows = range(self._model.count())
        labels = [self._model.value(index, label) for index in rows] if label else None
        values = {name: [self._model.value(index, name) for index in rows] for name in columns}
        if self.kind == "candlestick":
            self._set(labels, {self.y_label or "Price": list(zip(*values.values()))})
        else:
            self._set(labels, {name: Series(column, **options.get(name, {})) for name, column in values.items()})
        if self.view is not None:  # a changed row is no reason to lose the place
            self._keep_view(self.view)

    def append(self, label: Any, values: Any, keep: int | None = None) -> None:
        """Add one value to each series, for a chart that follows something. ``values`` is a dict of names to values, a list in
        the order of the series, or the value of the only one; a series without a value gets a gap. With ``keep`` the oldest
        are dropped so that at most that many stay. Any number of calls before the next idle moment make one drawing."""
        if keep is not None and (isinstance(keep, bool) or not isinstance(keep, int) or keep < 1):
            raise ValueError(f"keep must be a whole number of 1 or more, not {keep!r}")
        given = self._appended(values)
        self._release_model()
        if not self._specs:
            self._set([label], {name: [value] for name, value in given.items()})
            return
        if self._full is None:
            self.full_range()
        before, tail = self._full or (0.0, 1.0), self.view
        added = _Reader(self, None if self.kind in RAW else [label], {
            name: replace(spec, values=[given.get(name)], x=None, sizes=None) for name, spec in self._specs.items()}, self.scale)
        if self.scale != "category" and self.kind != "histogram":
            if not added.count:
                raise ValueError(f"label must be a {'date or time' if self.scale == 'time' else 'number'}, not {label!r}")
            place = added.tracks[0].xs[0]
            late = [track for track in self._all if track.mark != "point" and track.xs and track.xs[-1] > place]
            if late:
                raise ValueError(f"label must not lie before the last one, as {label!r} does")
        self._join(label, added, given)
        self.skipped += added.skipped
        dropped = self._trim(keep) if keep is not None else 0
        self._data_changed()
        if tail is not None:
            after = self.full_range()
            if tail[1] >= before[1] - (before[1] - before[0]) * 1e-9:  # the end was in view: stay with it
                self._keep_view((after[1] - (tail[1] - tail[0]), after[1]))
            elif self.scale == "category" and self.kind != "histogram":
                self._keep_view((tail[0] - dropped, tail[1] - dropped))
            else:
                self._keep_view(tail)

    def _appended(self, values: Any) -> dict[str, Any]:
        names = list(self._specs)
        if isinstance(values, Mapping):
            given = {str(name): value for name, value in values.items()}
            unknown = [name for name in given if names and name not in names]
            if unknown:
                raise ValueError(f"values name the series {unknown[0]!r}, which the chart does not have")
            if not given:
                raise ValueError("values must name at least one series")
            return given
        if not names:
            raise ValueError("values must be a dict of names to values while the chart has no series")
        if len(names) == 1 and (not isinstance(values, (list, tuple)) or (self.kind == "candlestick" and len(values) == 4) or (self.kind == "waterfall" and is_total(values))):
            return {names[0]: values}
        if not isinstance(values, (list, tuple)) or len(values) != len(names):
            raise ValueError(f"values must hold one value for each of the {len(names)} series, not {values!r}")
        return dict(zip(names, values))

    def _join(self, label: Any, added: _Reader, given: dict[str, Any]) -> None:
        """Put the values that were read at the ends of the series. Series that share their positions share one list."""
        shared: set[int] = set()
        if self._given is not None:  # the same list as the labels, but for a histogram
            self._given.append(label)
        for track, new in zip(self._all, added.tracks):
            if track.own and track.name not in given:
                continue
            spec, values = self._specs[track.name], self.series[track.name]
            value = new.values[0] if new.values else None
            if track.order is not None:
                track.order.append(len(values))
            values.append(value)
            spec.values.append(given.get(track.name))  # type: ignore[attr-defined]
            if track.values is not values:
                track.values.append(value)
            if track.own:
                spec.x.append(label)  # type: ignore[union-attr]
            if spec.sizes is not None:
                spec.sizes.append(None)  # type: ignore[attr-defined]
            if track.sizes is not None and track.sizes is not spec.sizes:
                track.sizes.append(None)
            if isinstance(track.xs, list) and id(track.xs) not in shared:
                shared.add(id(track.xs))
                track.xs.append(new.xs[0])
            track.whole = track.whole and value is not None
            if track.mark == "candle":
                for name in ("opens", "highs", "lows", "closes"):
                    getattr(track, name).extend(getattr(new, name))
        self.count = len(self._labels) if self._labels is not None else max(len(values) for values in self.series.values())
        self._ranges()

    def _ranges(self) -> None:
        for track in self._all:
            if isinstance(track.xs, range):
                track.xs = range(len(track.values))

    def _trim(self, keep: int) -> int:
        """Drop the oldest values beyond ``keep`` in each series; how many the labels lost."""
        dropped = max(0, len(self._given) - keep) if self._given is not None else 0
        if self.skipped:
            self.skipped -= self._skipped_before(keep, dropped)
        done: set[int] = set()  # series can share their positions

        def cut(each: Any, stay: slice | list[int]) -> None:
            if isinstance(each, list) and each and id(each) not in done:
                done.add(id(each))
                each[:] = each[stay] if isinstance(stay, slice) else [each[place] for place in stay]

        for track in self._all:
            spec, values = self._specs[track.name], self.series[track.name]
            lost = len(values) - keep
            if lost <= 0:
                continue
            for each in (values, spec.values, spec.x, spec.sizes):
                cut(each, slice(lost, None))
            stay: slice | list[int] = slice(lost, None)
            if track.order is not None:  # sorted by position: the oldest can be anywhere
                stay = [place for place, index in enumerate(track.order) if index >= lost]
                track.order = [index - lost for index in track.order if index >= lost]
            for each in (track.values, track.sizes, track.xs, track.opens, track.highs, track.lows, track.closes):
                cut(each, stay)
        if self._given is not None:
            del self._given[:dropped]
        self.count = min(self.count, keep)
        self._ranges()
        return dropped

    def _skipped_before(self, keep: int, dropped: int) -> int:
        """How many of the values that ``keep`` drops were counted as skipped."""
        def first(values: Any, lost: int) -> list[Any] | None:
            return None if values is None else list(values[:lost])

        old = {}
        for name, spec in self._specs.items():
            lost = max(0, len(spec.values) - keep)
            old[name] = replace(spec, values=list(spec.values[:lost]), x=first(spec.x, lost), sizes=first(spec.sizes, lost))
        return _Reader(self, first(self._labels, dropped), old, self.scale).skipped

    def _release_model(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
        self._unsubscribe, self._model = None, None

    def _destroyed(self, event: tk.Event) -> None:
        if event.widget is self:
            self._release_model()
            if self._settle is not None:
                look.cancel_later(self, self._settle)
                self._settle = None

    @property
    def labels(self) -> list[str]:
        """The labels as text, in the order of the values. One without a position is empty."""
        if self.scale == "category" or self._labels is None or not self._all or self._all[0].own:
            return [str(label) for label in self._labels or ()]
        texts, track = [""] * len(self._labels), self._all[0]
        for place in range(len(track.xs)):
            texts[track.given(place)] = self.position_text(track, place)
        return texts

    def label_at(self, index: int) -> str:
        """One label as text."""
        return str(self._labels[index]) if self._labels is not None and 0 <= index < len(self._labels) else ""

    def moment(self, seconds: float) -> Any:
        """A position on a time axis as a datetime."""
        return from_seconds(seconds, self.zone)

    def position_text(self, track: Track, index: int) -> str:
        """The label that belongs to a value: a label, a number, a date, or the limits of a bin."""
        custom = self.axes["x"].format
        if self.edges is not None:
            low, high = self.edges[index], self.edges[index + 1]
            return f"{custom(low)} to {custom(high)}" if custom else f"{shown(low)} to {shown(high)}"
        place = track.xs[index]
        if self.scale == "category":
            return str(custom(self.label_at(place))) if custom else self.label_at(place)
        if self.scale == "time":
            return str(custom(self.moment(place))) if custom else time_text(place, self.zone)
        return str(custom(place)) if custom else shown(place)

    # -- what is shown ---------------------------------------------------------------------

    @property
    def share(self) -> bool:
        """Whether the values are drawn as parts of 100 percent."""
        return self.kind == "stacked100" or (self.stacked == "share" and self.kind in STACKABLE)

    def _derive(self) -> None:
        """Compute what depends on the data and on which series are shown: piles, bins and distances."""
        if not self._stale:
            return
        self._stale, self._full = False, None
        self.tracks = list(self._all) if self.kind in BY_LABEL else [track for track in self._all if track.name not in self.hidden]
        self.edges, self.spacing = None, 1.0
        if self.kind == "histogram":
            self._derive_bins()
            return
        if self.kind == "waterfall":
            self.tracks = [add_up(track) for track in self._all[:1] if track.name not in self.hidden]
            return
        if self.kind == "boxplot":
            found = {track.name: summarize(track.values, self.axes["y"].log) for track in self.tracks}
            self.summaries = {name: summary for name, summary in found.items() if summary is not None}
            return
        piled = self.stacked if self.stacked is not None else self.kind in ("stacked", "stacked100", "area")
        for mark in ("bar", "area"):
            if piled and (mark == "bar" or self.kind == "area"):
                stack([track for track in self.tracks if track.mark == mark and track.axis == "left"], self.share)
        for track in self.tracks:
            if not piled and track.mark != "candle":
                track.stacked = False
        shared = next((track.xs for track in self.tracks if isinstance(track.xs, list) and track.mark in ("bar", "candle")), None)
        if shared is not None:
            gaps = [b - a for a, b in zip(shared, shared[1:]) if b > a]
            self.spacing = min(gaps) if gaps else 1.0 if self.scale == "number" else 86400.0

    def _derive_bins(self) -> None:
        found = [value for track in self._all for value in track.values if value is not None]
        if not found:
            self.tracks = []
            return
        edges = bin_edges(found, self.bins)
        self.edges, self.spacing = edges, min(b - a for a, b in zip(edges, edges[1:]))
        centres = [(a + b) / 2 for a, b in zip(edges, edges[1:])]
        self.tracks = [replace(track, xs=centres, values=count_in_bins([value for value in track.values if value is not None], edges), whole=True, order=None)
                       for track in self.tracks]

    def full_range(self) -> tuple[float, float]:
        """The whole range of the label axis, in its own units: label numbers, numbers or seconds."""
        self._derive()
        if self._full is None:
            self._full = self._find_range()
        return self._full

    def _find_range(self) -> tuple[float, float]:
        if self.kind == "boxplot":
            return -0.5, max(1, len(self.tracks)) - 0.5  # one place for each box
        if self.edges is not None:
            low, high = self.edges[0], self.edges[-1]
        elif self.scale == "category" or self.kind == "histogram":
            return -0.5, max(1, self.count) - 0.5
        else:
            lists = {id(track.xs): track.xs for track in self.tracks if len(track.xs)}
            low, high = min((min(xs) for xs in lists.values()), default=0.0), max((max(xs) for xs in lists.values()), default=1.0)
            if any(track.mark in ("bar", "candle") for track in self.tracks):
                low, high = low - self.spacing / 2, high + self.spacing / 2
            elif self.kind == "scatter" and self.scale == "number":
                ticks = nice_ticks(low, high, 6)
                low, high = ticks[0], ticks[-1]
            elif self.kind == "scatter":
                low, high = low - (high - low) * 0.03, high + (high - low) * 0.03
        settings = self.axes["x"]
        low, high = low if settings.minimum is None else settings.minimum, high if settings.maximum is None else settings.maximum
        if high <= low:
            half = 1800.0 if self.scale == "time" else abs(low) * 0.05 or 0.5
            low, high = low - half, low + half
        return low, high

    def set_visible(self, name: str, visible: bool = True) -> None:
        """Hide or show a series, or a label of a pie, as a click on its legend entry does."""
        names = [str(label) for label in self._labels or ()] if self.kind in BY_LABEL else list(self.series)
        if name not in names:
            raise ValueError(f"name must be one of {', '.join(names) or 'the series, and there are none'}, not {name!r}")
        if visible == (name not in self.hidden):
            return
        (self.hidden.discard if visible else self.hidden.add)(name)
        self._stale = True
        if self.view is not None and any(track.name not in self.hidden for track in self._all):
            self._keep_view(self.view)  # what is left may lie elsewhere
        self._hide_tip()
        self._soon()

    def toggle(self, name: str) -> None:
        """Hide a series that is shown, or show one that is hidden."""
        self.set_visible(name, name in self.hidden)

    # -- axes and references ---------------------------------------------------------------

    def set_axis(self, axis: str, *, minimum: Any = KEEP, maximum: Any = KEEP, log: bool = KEEP, zero: bool | None = KEEP,
                 format: Callable[[Any], str] | None = KEEP, label: str = KEEP) -> None:  # noqa: A002 - the word for it
        """Change an axis: ``x`` is the one with the labels (also when it is upright), ``y`` that of the values and ``y2`` the
        second one. ``minimum`` and ``maximum`` fix an end (None lets the data decide), ``log`` makes the axis logarithmic,
        ``zero`` says whether zero has to be on it, ``format`` turns a value into text, ``label`` names it."""
        if axis not in self.axes:
            raise ValueError(f"axis must be x, y or y2, not {axis!r}")
        old = self.axes[axis]
        new = replace(old)
        if log is not KEEP:
            if log and (axis == "x" or self._adds_up()):
                raise ValueError("log cannot be used on the x axis" if axis == "x" else f"log cannot be used with the kind {self.kind!r}: its parts add up from zero")
            new.log = bool(log)
        for name, value in (("minimum", minimum), ("maximum", maximum)):
            if value is not KEEP:
                if value is not None and axis == "x" and self._scale_now() == "category":
                    raise ValueError(f"{name} of the x axis needs x_scale='number' or 'time'; use zoom_to for labels")
                setattr(new, name, None if value is None else self._end(name, value, axis))
        if new.minimum is not None and new.maximum is not None and new.minimum >= new.maximum:
            raise ValueError(f"minimum must be below maximum, not {new.minimum!r} and {new.maximum!r}")
        if new.log and any(end is not None and end <= 0 for end in (new.minimum, new.maximum)):
            raise ValueError("minimum and maximum of a logarithmic axis must be above zero")
        if format is not KEEP:
            if format is not None and not callable(format):
                raise ValueError(f"format must be a function of one value, not {format!r}")
            new.format = format
        if zero is not KEEP:
            new.zero = zero
        self.axes[axis] = new
        if axis == "x":
            for name, value in (("minimum", minimum), ("maximum", maximum)):
                if value is None:
                    self._limits.pop(name, None)
                elif value is not KEEP:
                    self._limits[name] = value
        if label is not KEEP:
            setattr(self, {"x": "x_label", "y": "y_label", "y2": "y2_label"}[axis], label)
        self._full, self._stale = None, True
        self.skipped += self._under_zero(new, axis) - self._under_zero(old, axis)
        self._soon()

    def _adds_up(self) -> bool:
        """Whether the values are drawn as parts of a whole, which a logarithmic axis cannot show."""
        return self.kind in NO_LOG or bool(self.stacked and self.kind in STACKABLE) or (self.kind == "area" and self.stacked is None)

    def _scale_now(self) -> str:
        """The scale of the label axis; before there is data, the one that was asked for."""
        if self.kind == "histogram":
            return "number"
        return self.scale if self._specs else self.x_scale or ("number" if self.kind == "scatter" else "category")

    def _end(self, name: str, value: Any, axis: str) -> float:
        if axis == "x" and (self._scale_now() == "time" or isinstance(value, date)):
            return self._time_end(name, value)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"{name} must be a finite number, not {value!r}")
        return float(value)

    def _time_end(self, name: str, value: Any) -> float:
        try:
            return seconds_in(value, self.zone)
        except (ValueError, OverflowError, OSError):
            raise ValueError(f"{name} must be a date or time, not {value!r}") from None

    def _under_zero(self, settings: Axis, axis: str) -> int:
        """How many values a logarithmic axis cannot show."""
        if not settings.log or axis == "x" or self.kind == "histogram":
            return 0
        side = "left" if axis == "y" else "right"
        return sum(1 for track in self._all if track.axis == side for value in track.values if value is not None and (min(value) if isinstance(value, tuple) else value) <= 0)

    def add_reference(self, value: Any, label: str = "", axis: str = "y", colour: str = "") -> Reference:
        """A dashed line at ``value`` with a label. On the x axis ``value`` is a label, its number, a number or a date."""
        return self._refer(Reference(axis, value, None, str(label), colour))

    def add_band(self, low: Any, high: Any, label: str = "", axis: str = "y", colour: str = "") -> Reference:
        """A tinted band between two values with a label."""
        if high is None:
            raise ValueError("high must be a value, not None")
        return self._refer(Reference(axis, low, high, str(label), colour))

    def _refer(self, mark: Reference) -> Reference:
        if mark.axis not in self.axes:
            raise ValueError(f"axis must be x, y or y2, not {mark.axis!r}")
        self.check_colour(mark.colour)
        for name, value in (("low" if mark.high is not None else "value", mark.low), ("high", mark.high)):
            if value is not None or name != "high":
                self._reference_place(mark, name, value)
        self._references.append(mark)
        self._soon()
        return mark

    def _reference_place(self, mark: Reference, name: str, value: Any) -> float | None:
        """A value of a reference in the units of its axis; None for a label the chart does not have."""
        if mark.axis == "x" and isinstance(value, str) and self._scale_now() == "category":
            return next((float(index) for index, label in enumerate(self._labels or ()) if str(label) == value), None)
        if mark.axis == "x" and isinstance(value, str):
            return self._time_end(name, value)
        return self._end(name, value, mark.axis)

    def remove_reference(self, mark: Reference) -> None:
        """Take away a line or band that ``add_reference`` or ``add_band`` returned."""
        if mark not in self._references:
            raise ValueError(f"mark is not on this chart: {mark!r}")
        self._references.remove(mark)
        self._soon()

    def clear_references(self) -> None:
        """Take away all lines and bands."""
        self._references.clear()
        self._soon()

    @property
    def references(self) -> list[Reference]:
        """The lines and bands that can be shown, in the units of their axes and with the lower end first."""
        found = []
        for mark in self._references:
            try:
                low, high = self._reference_place(mark, "value", mark.low), None if mark.high is None else self._reference_place(mark, "high", mark.high)
            except ValueError:  # a label, and the data has dates or numbers since
                continue
            if low is None or (mark.high is not None and high is None):
                continue
            if high is not None and high < low:
                low, high = high, low
            found.append(replace(mark, low=low, high=high))
        return found

    def reference_values(self, axis: str) -> list[tuple[float, float]]:
        """The values that references need room for on a value axis."""
        return [(mark.low, mark.low if mark.high is None else mark.high) for mark in self.references if mark.axis == axis]

    def check_colour(self, colour: str, name: str = "colour") -> None:
        """Raise ``ValueError`` unless ``colour`` is empty, a colour of the theme or one of Tk."""
        if colour and colour not in look.TOKENS:
            try:
                self.winfo_rgb(colour)
            except tk.TclError:
                raise ValueError(f"{name} must be a colour of the theme or of Tk, not {colour!r}") from None

    # -- zoom ------------------------------------------------------------------------------

    @property
    def view_range(self) -> tuple[Any, Any]:
        """The first and last position on screen: label numbers, numbers, or datetimes on a time axis."""
        start, end = self.view or self.full_range()
        if self.scale == "category" and self.kind != "histogram":
            return math.ceil(start), math.floor(end)
        return (self.moment(start), self.moment(end)) if self.scale == "time" else (start, end)

    @property
    def zoomed(self) -> bool:
        """Whether less than everything is shown."""
        return self.view is not None or self.view_y is not None

    def zoom_to(self, start: Any, end: Any, y: tuple[float, float] | None = None) -> None:
        """Show the part from ``start`` to ``end``: the numbers of the first and last label, two numbers, or two dates. ``y``
        fixes the range of the values too; without it they fill the height."""
        if self.kind in (*BY_LABEL, "radar", "boxplot"):
            raise ValueError(f"the kind {self.kind!r} has no axis to zoom along")
        low, high = self._end("start", start, "x"), self._end("end", end, "x")
        if low > high:
            raise ValueError(f"start must not lie after end, as {start!r} and {end!r} do")
        if self.scale == "category" and self.kind != "histogram":
            low, high = round(low) - 0.5, round(high) + 0.5
        if y is not None:
            pair = tuple(y) if isinstance(y, (list, tuple)) else ()
            bottom, top = (self._end("y", end, "y") for end in pair) if len(pair) == 2 else (0.0, 0.0)
            if bottom >= top or (self.axes["y"].log and bottom <= 0):
                raise ValueError(f"y must be a lower and a higher value, not {y!r}")
            y = bottom, top
        self.set_view(low, high, y)

    def reset_zoom(self) -> None:
        """Show everything again."""
        self.set_view(*self.full_range())

    def set_view(self, start: float, end: float, y: tuple[float, float] | None = None) -> bool:
        """Show a part of the label axis, given in its units; whether that changed anything. It is cut to what there is."""
        full = self.full_range()
        view = self._fitting(start, end)
        if view == (self.view or full) and y == self.view_y:
            return False
        self.view, self.view_y = None if view == full else view, y
        if self._drawn != (0, 0):
            self._in_motion()
        self._soon()
        if self.on_zoom is not None:
            self.on_zoom(*self.view_range)
        return True

    def _fitting(self, start: float, end: float) -> tuple[float, float]:
        """A range cut to the data and, for labels, widened to whole ones."""
        low, high = self.full_range()
        start, end = min(max(start, low), high), max(min(end, high), low)
        if self.scale == "category" and self.kind != "histogram":
            first, last = round(start + 0.5), round(end - 0.5)  # the first and last label
            if last < first:
                first = last = min(max(round((start + end) / 2), 0), self.count - 1)
            return max(low, first - 0.5), min(high, last + 0.5)
        least = max((high - low) * 1e-6, max(abs(low), abs(high)) * 1e-12)
        if end - start < least:
            middle = min(max((start + end) / 2, low + least / 2), high - least / 2)
            start, end = middle - least / 2, middle + least / 2
        slack = (high - low) * 1e-9
        return low if start - low <= slack else start, high if high - end <= slack else end

    def _keep_view(self, view: tuple[float, float]) -> None:
        """Hold on to a view after the data changed."""
        full = self.full_range()
        if view[1] <= full[0] or view[0] >= full[1]:
            self.view = None
            return
        kept = self._fitting(*view)
        self.view = None if kept == full else kept

    def zoom_by(self, factor: float, at: float | None = None) -> bool:
        """Show ``factor`` times as much as now (below one zooms in) and keep the position ``at`` where it is, or the middle."""
        if not 0 < factor < math.inf:
            raise ValueError(f"factor must be {'finite' if factor == math.inf else 'above zero'}, not {factor!r}")
        full = self.full_range()
        start, end = self.view or full
        at = (start + end) / 2 if at is None else at
        wide = (end - start) * factor
        if self.scale == "category" and self.kind != "histogram":  # at least one label more or less
            count = round(end - start)
            wide = max(1, min(count - 1, round(wide)) if factor < 1 else max(count + 1, round(wide)))
        if wide >= full[1] - full[0]:
            return self.set_view(*full) if self.zoomed else False
        begin = at - (at - start) * wide / (end - start)
        if self.scale == "category" and self.kind != "histogram":
            begin = round(begin + 0.5) - 0.5
        begin = min(max(begin, full[0]), full[1] - wide)
        y = self.view_y
        if y is not None:
            middle, half = (y[0] + y[1]) / 2, (y[1] - y[0]) / 2 * factor
            y = (middle - half, middle + half) if not self.axes["y"].log else y
        return self.set_view(begin, begin + wide, y)

    def pan(self, part: float, part_y: float = 0.0) -> bool:
        """Move the view by ``part`` of its width, and by ``part_y`` of its height when that is zoomed as well."""
        full = self.full_range()
        start, end = self.view or full
        by = part * (end - start)
        if self.scale == "category" and self.kind != "histogram" and part:
            by = math.copysign(max(1, round(abs(by))), part)
        by = min(max(by, full[0] - start), full[1] - end)
        y = self.view_y
        if y is not None and not self.axes["y"].log:
            lift = part_y * (y[1] - y[0])
            y = y[0] + lift, y[1] + lift
        return self.set_view(start + by, end + by, y)

    # -- drawing ---------------------------------------------------------------------------

    def apply_palette(self, colours: dict[str, str] | None) -> None:
        """Colours the designer chose for the preview; a running program gets them from its theme."""
        self._override = colours
        self.redraw()

    def use_design_size(self) -> None:
        """Draw text at the size the stored box assumes (the IDE's designer calls this on a HiDPI display)."""
        self.design_size = True
        self.redraw()

    def show_sample(self) -> None:
        """Fill the chart with made-up numbers (the designer uses it so an empty chart still looks like one)."""
        letters, one, two = ["A", "B", "C", "D", "E"], [3, 5, 4, 7, 6], [2, 3, 6, 4, 8]
        if self.kind == "waterfall":
            self.set_data(["Sales", "Returns", "Fees", "Net", "Grants"], {"Cash": [120, -30, -25, "total", 40]})
        elif self.kind == "funnel":
            self.set_data(["Visits", "Carts", "Orders", "Paid"], {"Shop": [1000, 620, 310, 240]})
        elif self.kind in ROUND:
            self.set_data(letters, {"Share": [30, 25, 20, 15, 10]})
        elif self.kind == "candlestick":
            self.set_data(letters, {"Price": [(3, 6, 2, 5), (5, 7, 4, 6), (6, 6.5, 3, 4), (4, 8, 4, 7), (7, 7.5, 5, 6)]})
        elif self.kind == "boxplot":
            self.set_data(None, {"Mon": [12, 14, 15, 17, 18, 21, 22, 24, 41], "Tue": [9, 11, 16, 19, 23, 27, 30, 33], "Wed": [2, 18, 20, 21, 22, 23, 25, 29]})
        elif self.kind == "histogram":
            self.set_data(None, {"One": [value + step / 4 for value in (1, 2, 2, 3, 3, 3, 4, 4, 5) for step in range(3)]})
        else:
            scale = self.x_scale or ("number" if self.kind == "scatter" else "category")
            labels: list[Any] = letters if scale == "category" else [1, 2, 3, 4, 5] if scale == "number" else [date(2024, 1, day) for day in range(1, 6)]
            self.set_data(labels, {"One": one, "Two": two})

    def invalidate(self) -> None:
        """Draw again once the event loop is idle."""
        self._soon()

    def _apply_enabled(self) -> None:
        self._press = None

    def _soon(self) -> None:
        if self._job is None:
            self._job = look.later(self, self._run)

    def _run(self) -> None:
        self._job = None
        moving, self._moving = self._moving, False
        self.redraw(quick=moving)
        if moving:
            if self._settle is not None:
                look.cancel_later(self, self._settle)
            self._settle = look.later(self, self._settled, SETTLE)

    def _resized(self) -> None:
        """A chart that was drawn before is being dragged to a new size: draw it the quick way until that stops."""
        if self._drawn != (0, 0) and self._drawn != (self.winfo_width(), self.winfo_height()):
            self._in_motion()
        self._soon()

    def _in_motion(self) -> None:
        if self._settle is not None:
            look.cancel_later(self, self._settle)
            self._settle = None
        self._moving = True

    def _settled(self) -> None:
        self._settle = None
        self.redraw()

    def _palette(self) -> tuple[dict[str, str], tuple[str, ...]]:
        colours = look.colours(self, self._override)
        red, green, blue = (part >> 8 for part in self.winfo_rgb(colours["window"]))
        dark = (0.299 * red + 0.587 * green + 0.114 * blue) < 128
        return colours, SERIES_DARK if dark else SERIES_LIGHT

    def redraw(self, quick: bool = False) -> None:
        """Draw what changed since the last time. ``quick`` leaves the smooth edges out."""
        width, height = self.winfo_width(), self.winfo_height()
        self._drawn = (width, height) if width > 1 else (0, 0)
        self._sheet, self._plot = self._compose(width, height)
        self.configure(background=self._sheet.back)
        self._sheet.layers["button"] = self._reset_parts()
        self._sheet.layers["focus"] = self._focus_parts()
        self._painter.SMOOTH_LENGTH = self.SMOOTH_LENGTH
        self._painter.show(self._sheet.layers, quick)
        self._again()

    def _compose(self, width: int, height: int) -> tuple[Sheet, Any]:
        """Lay out the whole chart for a size. The plot is None when there is nothing to show or no room for it."""
        colours, shades = self._palette()
        sheet = Sheet(self, look.behind(self, self._override), colours, shades, shades is SERIES_DARK, width)
        self._entries, self._strip = [], (0, 0, 0, 0)
        if width < 40 or height < 40:
            return sheet, None
        pad = sheet.px(12)
        top: float = pad
        if self.title:
            sheet.add("frame", Text(pad, pad, sheet.fit(self.title, width - 2 * pad, 1.1, "bold"), colours["text"], "nw", 1.1, "bold"))
            top = pad + sheet.height(1.1, "bold") + pad
        problem = self._problem()
        if problem == "No data":
            sheet.add("frame", Text(width / 2, height / 2, problem, sheet.muted))
            return sheet, None
        self._derive()
        bottom: float = height - pad
        names = self._legend_names()
        if self.legend and len(names) > (0 if self.kind in (*BY_LABEL, "waterfall") else 1):
            bottom = self._draw_legend(sheet, names, width, bottom, (height - top) * 0.4) - pad
        if self.skipped:
            text = sheet.fit(f"{self.skipped} value(s) skipped", width - 2 * pad, 0.8)
            sheet.add("frame", Text(width - pad, height - 2, text, sheet.muted, "se", 0.8))
            bottom = min(bottom, height - 4 - sheet.height(0.8))
        if problem:
            sheet.add("frame", Text(width / 2, (top + bottom) / 2, sheet.fit(problem, width - 2 * pad), sheet.muted))
            return sheet, None
        kind = Funnel if self.kind == "funnel" else Pie if self.kind in ROUND else Radar if self.kind == "radar" else Heat if self.kind == "heatmap" else Waterfall if self.kind == "waterfall" else BoxPlot if self.kind == "boxplot" else Plane
        tall = sheet.px(36) if self.overview and kind is Plane and self.kind != "hbar" else 0
        plot = kind(self, sheet, (pad, top, width - pad, bottom - (tall + pad if tall else 0)))
        if not plot.fits:
            return sheet, None
        if tall:
            self._strip_parts(sheet, plot, bottom - tall, bottom)  # type: ignore[arg-type]
        return sheet, plot

    def _problem(self) -> str:
        """Why there is nothing to draw, or an empty text."""
        if not self._all or not any(value is not None for track in self._all for value in track.values):
            return "No data"
        if self.kind in BY_LABEL:
            values = self._all[0].values
            if not any((value or 0) > 0 for value in values):
                return "No data"
            return "" if any((value or 0) > 0 and self.label_at(index) not in self.hidden for index, value in enumerate(values)) else "Everything is hidden"
        shown = self._all[:1] if self.kind == "waterfall" else self._all
        return "" if any(track.name not in self.hidden for track in shown) else "Everything is hidden"

    def _legend_names(self) -> list[tuple[str, str, int, str]]:
        """The name, text, place and own colour of each legend entry. Rows of a heat map have their names beside them."""
        if self.kind in BY_LABEL:
            return [(self.label_at(index), self.label_at(index), index, "") for index in range(self.count)]
        if self.kind == "heatmap":
            return []
        if self.kind == "waterfall":  # what the looks of the bars mean
            found = {"Total" if isinstance(value, tuple) else "Decrease" if value < 0 else "Increase"
                     for value in self._all[0].values if value is not None}
            return [(step, step, number, "") for number, step in enumerate(STEPS) if step in found]
        return [(track.name, f"{track.name} (right)" if track.axis == "right" else track.name, track.number, track.colour) for track in self._all]

    def _draw_legend(self, sheet: Sheet, names: list[tuple[str, str, int, str]], width: int, bottom: float, most: float) -> float:
        """Rows of swatch and name along the bottom; returns the top of the legend."""
        pad, swatch, beside, apart, line = sheet.px(12), sheet.px(10), sheet.px(6), sheet.px(18), sheet.px(20)
        room = width - 2 * pad
        rows: list[list[tuple[str, str, int, str, int]]] = [[]]
        used, left_out, limit = 0, 0, max(1, int(most / line))
        for number, (name, text, place, own) in enumerate(names):
            text = sheet.fit(text, min(room - swatch - beside, sheet.px(220)))
            size = sheet.measure(text) + swatch + beside + apart
            if rows[-1] and used + size - apart > room:
                if len(rows) == limit:
                    left_out = len(names) - number
                    break
                rows.append([])
                used = 0
            rows[-1].append((name, text, place, own, size))
            used += size
        if left_out:
            more = f"and {left_out} more"
            while len(rows[-1]) > 1 and used + sheet.measure(more) > room:
                used -= rows[-1].pop()[4]
                left_out += 1
                more = f"and {left_out} more"
        y = bottom - line * len(rows)
        for number, row in enumerate(rows):
            tail = sheet.measure(more) + apart if left_out and number == len(rows) - 1 else 0
            x = (width - sum(entry[4] for entry in row) - tail + apart) / 2
            centre = y + number * line + line / 2
            for name, text, place, own, size in row:
                colour, off = sheet.shade(place, own), name in self.hidden
                faded = sheet.colours["text_disabled"]
                mark: Any = Disc(x + swatch / 2, centre, swatch, sheet.back if off else colour, faded if off else "", sheet.px(3) / 2, tag="swatch")
                if self.kind == "waterfall":  # a small bar of each look, which cannot be clicked
                    fill, border = step_look(sheet, name)
                    top = round(centre - swatch / 2)
                    mark = Block(round(x), top, round(x) + round(swatch), top + round(swatch), fill, "all", 2, border, "swatch", 2)
                    sheet.add("legend", mark, Text(x + swatch + beside, centre, text, sheet.muted, "w", tag="entry"))
                    x += size
                    continue
                if sheet.classic:  # a small square with a line around it
                    top = round(centre - swatch / 2)
                    mark = Block(round(x), top, round(x) + round(swatch), top + round(swatch), sheet.back if off else colour,
                                 border=faded if off else sheet.colours["text"], tag="swatch")
                sheet.add("legend", mark,
                          Text(x + swatch + beside, centre, text, faded if off else sheet.muted, "w", tag="entry"))
                self._entries.append((name, (x - sheet.px(6), centre - line / 2, x + size - apart + sheet.px(6), centre + line / 2)))
                x += size
            if tail:
                sheet.add("legend", Text(x, centre, more, sheet.muted, "w"))
        return y

    # -- questions -------------------------------------------------------------------------

    @property
    def hits(self) -> list[tuple[str, tuple[float, ...], str]]:
        """What is on screen: the shape, its place and its text for every point, bar and wedge that was drawn."""
        return [(hit.shape, hit.geometry, hit.text()) for hit in self._plot.hits()] if self._plot is not None else []

    def tooltip_at(self, x: float, y: float) -> str | None:
        """The text for the point, bar or wedge under (x, y), if any."""
        hit = self._plot.pick(x, y) if self._plot is not None else None
        return hit.text() if hit is not None else None

    def values_at(self, x: float, y: float) -> tuple[str, list[tuple[str, Any, str]]] | None:
        """What the tooltip shows at (x, y): the label, and ``(series, value, colour)`` for each value there. None
        outside the axes, on an empty label and away from the wedges."""
        spot = self._plot.find(x, y) if self._plot is not None else None
        return None if spot is None else self._plot.values(spot)

    def to_svg(self, path: str | os.PathLike[str] | None = None, width: int | None = None, height: int | None = None) -> str:
        """The chart as an SVG picture, written to ``path`` when one is given. It has the size of the widget unless
        told otherwise, and shows the part that is in view. The chart does not have to be on the screen."""
        sizes = []
        for name, given, now in (("width", width, self.winfo_width()), ("height", height, self.winfo_height())):
            if given is not None and (isinstance(given, bool) or not isinstance(given, int) or not 40 <= given <= 32000):
                raise ValueError(f"{name} must be a whole number from 40 to 32000, not {given!r}")
            sizes.append(given or max(40, now if now > 1 else int(float(self.cget(name)))))
        kept = self._entries, self._strip
        try:
            sheet, _plot = self._compose(*sizes)
        finally:
            self._entries, self._strip = kept
        text = chart_svg.document(self, sheet.layers, *sizes, sheet.back, self.title or f"{self.kind} chart")
        if path is not None:
            FilePath(path).write_text(text, encoding="utf-8")
        return text


class _Reader:
    """Turns what the application hands over into tracks. It raises ``ValueError`` before anything of the chart changes."""

    def __init__(self, chart: Chart, labels: list[Any] | None, series: Mapping[str, Sequence[Any] | Series], scale: str = "") -> None:
        self.chart, self.kind = chart, chart.kind
        self.skipped = 0
        self.zone: tzinfo | None = chart.zone if scale else None  # with a scale the values join those of the chart
        self._zone_known = bool(scale)
        self.series: dict[str, list[Any]] = {}
        self.given = labels
        self.specs: dict[str, Series] = {}
        self.tracks: list[Track] = []
        given = {str(name): value if isinstance(value, Series) else Series(value) for name, value in series.items()}
        if self.kind in RAW:
            labels = None
        elif labels is None and given and not all(spec.x is not None for spec in given.values()):
            raise ValueError(f"labels are needed for the kind {self.kind!r} unless every series has its own x")
        self.labels = labels
        self.scale = scale or self._scale(labels, given)
        shared, order = (range(0), None) if labels is None else self._places(labels)
        self.count = len(shared) if labels is not None else 0
        marks = self._marks(given)
        for number, (name, spec) in enumerate(given.items()):
            self._check(name, spec, marks[name], labels)
            read = self._candle if marks[name] == "candle" else self._change if self.kind == "waterfall" else self._number
            values = [read(value) for value in spec.values]
            sizes = None if spec.sizes is None else [self._size(size) for size in spec.sizes]
            own = spec.x is not None
            xs, places = self._places(list(spec.x)) if spec.x is not None else (range(len(values)) if labels is None else shared, order)
            self.series[name] = values
            self.specs[name] = replace(spec, values=list(spec.values), sizes=None if spec.sizes is None else list(spec.sizes), x=None if spec.x is None else list(spec.x))
            track = Track(name, number, marks[name], spec.axis, spec.colour, values, xs, own, sizes=sizes, order=None if places is None else list(places))
            if places is not None:
                track.values = [values[index] for index in places]
                track.sizes = None if sizes is None else [sizes[index] for index in places]
            track.whole = None not in track.values
            if track.mark == "candle":
                track.opens, track.highs, track.lows, track.closes = ([None if value is None else value[part] for value in track.values] for part in range(4))
            self.tracks.append(track)
            if labels is None:
                self.count = max(self.count, len(values))
        self._count_unshown()

    def _scale(self, labels: list[Any] | None, given: dict[str, Series]) -> str:
        if self.kind == "histogram":
            return "number"
        if self.kind in ("heatmap", "radar", "hbar", "waterfall", "boxplot", *BY_LABEL):
            if self.chart.x_scale not in (None, "category"):
                raise ValueError(f"x_scale {self.chart.x_scale!r} cannot be used with the kind {self.kind!r}")
            return "category"
        if self.chart.x_scale is not None:
            return self.chart.x_scale
        if self.kind == "scatter" or any(spec.x is not None for spec in given.values()):
            places = labels if labels is not None else [x for spec in given.values() for x in list(spec.x or ())[:50]]
            first = next((place for place in places if place is not None and place != ""), 0)
            return "time" if isinstance(first, date) else "number"
        return "category"

    def _places(self, given: list[Any]) -> tuple[Any, list[int] | None]:
        """Positions in rising order, and the index each one had when that is not its place."""
        if self.scale == "category":
            return range(len(given)), None
        places: list[float | None] = []
        for value in given:
            place = self._moment(value) if self.scale == "time" else self._number(value)
            if place is None and value in (None, ""):
                self.skipped += 1  # a point without a position cannot be shown, unlike a gap in a line
            places.append(place)
        if None not in places and all(a <= b for a, b in zip(places, places[1:])):  # type: ignore[operator]
            return places, None
        order = sorted((index for index, place in enumerate(places) if place is not None), key=lambda index: places[index])  # type: ignore[arg-type,return-value]
        return [places[index] for index in order], order

    def _moment(self, value: Any) -> float | None:
        if value is None or value == "":
            return None
        try:
            if not self._zone_known:  # the first one decides
                self.zone, self._zone_known = to_seconds(value)[1], True
            return seconds_in(value, self.zone)
        except (ValueError, OverflowError, OSError):
            self.skipped += 1
            return None

    def _marks(self, given: dict[str, Series]) -> dict[str, str]:
        default = DEFAULT_MARK.get(self.kind, "bar")
        marks = {name: spec.kind or default for name, spec in given.items()}
        if self.kind == "combo" and len(given) > 1 and all(spec.kind is None for spec in given.values()):
            marks[list(given)[-1]] = "line"
        return marks

    def _check(self, name: str, spec: Series, mark: str, labels: list[Any] | None) -> None:
        if spec.kind is not None and spec.kind not in MIXED.get(self.kind, ()):
            raise ValueError(f"series {name!r}: kind {spec.kind!r} cannot be used in a chart of the kind {self.kind!r}")
        if spec.x is not None and (mark not in ("line", "point") or self.kind not in ("line", "scatter")):
            raise ValueError(f"series {name!r}: x can be used for lines and points in a line or scatter chart only")
        if spec.x is None and labels is not None and len(spec.values) != len(labels):
            raise ValueError(f"series {name!r} has {len(spec.values)} values for {len(labels)} labels")
        if spec.sizes is not None and mark != "point":
            raise ValueError(f"series {name!r}: sizes are for points, not for {mark!r}")
        if spec.axis == "right" and self.kind not in TWO_SIDED:
            raise ValueError(f"series {name!r}: axis 'right' cannot be used in a chart of the kind {self.kind!r}")
        piled = self.chart.stacked if self.chart.stacked is not None else self.kind in ("stacked", "stacked100", "area")
        if spec.axis == "right" and piled and (mark == "bar" or (mark == "area" and self.kind == "area")):
            raise ValueError(f"series {name!r}: axis 'right' cannot be used for parts that are stacked")
        self.chart.check_colour(spec.colour, f"series {name!r}: colour")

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

    def _change(self, value: Any) -> float | tuple[str, float | None] | None:
        """A step of a waterfall: a number, ``"total"`` or ``("total", level)``."""
        if is_total(value):
            if isinstance(value, str):
                return "total", None
            level = self._number(value[1])
            return None if level is None and value[1] not in (None, "") else ("total", level)
        return self._number(value)

    def _size(self, value: Any) -> float | None:
        size = self._number(value)
        return None if size is None else max(0.0, size)

    def _candle(self, value: Any) -> tuple[float, float, float, float] | None:
        """Open, high, low and close; what is not four numbers, or has a high below another one, is skipped."""
        if value is None or value == "" or (isinstance(value, tuple) and all(part is None for part in value)):
            return None
        before = self.skipped
        parts = [self._number(part) for part in value] if isinstance(value, (list, tuple)) else []
        self.skipped = before
        if len(parts) == 4 and None not in parts:
            begun, high, low, ended = parts
            if low <= min(begun, ended) and high >= max(begun, ended):  # type: ignore[operator,type-var]
                return begun, high, low, ended  # type: ignore[return-value]
        self.skipped += 1
        return None

    def _count_unshown(self) -> None:
        """What a pie or a logarithmic axis has no place for."""
        if self.kind in BY_LABEL and self.tracks:
            self.skipped += sum(1 for value in self.tracks[0].values if value is not None and value < 0)
        if self.kind == "histogram":
            return
        for track in self.tracks:
            if self.chart.axes["y" if track.axis == "left" else "y2"].log:
                self.skipped += sum(1 for value in track.values if value is not None and (min(value) if isinstance(value, tuple) else value) <= 0)


__all__ = ["Chart", "KINDS", "Reference", "Series", "area_png", "nice_ticks", "shown", "tick_labels", "wheel_png"]
