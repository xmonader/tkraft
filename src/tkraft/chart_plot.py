"""The charts of ``chart`` that have two axes: lines, bars, areas, points, candles and the heat map. Standard library only.

    plot = Plane(chart, sheet, (left, top, right, bottom))   # fills the layers of the sheet
    plot.find(x, y)                                          # the Spot under the pointer, or None
    plot.tip(spot)                                           # the title and the rows of its tooltip

A plot reads its data from the chart, computes where everything goes, and answers what lies at a place. It draws
nothing itself: see ``chart_scene``.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Sequence
from typing import Any, NamedTuple

from . import paint as paint
from .chart_data import Nearest, Track, closest, columns, extent, largest, runs_of, thin_runs
from .chart_paint import HAZE, cells_png, cloud_png
from .chart_scale import log_ceil, log_floor, log_ticks, nice_ticks, shown, tick_labels, ticks_inside, time_ticks
from .chart_scene import (
    Block,
    Disc,
    Fade,
    Hit,
    Path,
    Picture,
    Point,
    Ribbon,
    Rule,
    Sheet,
    Text,
    apart,
    clamp_edge,
    clip_run,
)

CROWDED = 1500  # points on screen above which they become one picture
SLIP = 1e-6  # pixels a place may lie outside the axes through rounding errors alone
REACH = 12  # design pixels from the pointer to a point that still count as on it
HEAT_LIGHT = ("#dbeafd", "#84b9f3", "#257de0", "#0e3d7e")
HEAT_DARK = ("#1b2c47", "#1757ac", "#519ced", "#cce3fd")
COLD_LIGHT, COLD_DARK = ("#0f4a96", "#6aabf1", "#e9ebef", "#ee8a86", "#a81f26"), ("#9dc8f7", "#2370cd", "#363b46", "#c24546", "#ffa9a4")
Row = tuple[str, str, str]  # colour, name and value in a tooltip


class Spot(NamedTuple):
    """What a tooltip is about: a label, or one point of the series ``track``."""

    index: int
    track: str = ""


class Values(NamedTuple):
    """The range of a value axis and its ticks."""

    low: float
    high: float
    ticks: list[float]
    texts: list[str]
    log: bool

    def part(self, value: float) -> float:
        """Where a value lies between the two ends, 0 to 1 (beyond that when it is outside)."""
        if self.log:
            if value <= 0:
                return -1.0
            return (math.log10(value) - math.log10(self.low)) / (math.log10(self.high) - math.log10(self.low))
        return (value - self.low) / (self.high - self.low)


class Plane:
    """Everything between two axes. ``along`` is the direction of the labels and ``across`` that of the values: they
    are x and y, or the other way round for horizontal bars."""

    zoomable = True

    def __init__(self, chart: Any, sheet: Sheet, box: tuple[float, float, float, float]) -> None:
        self.chart, self.sheet = chart, sheet
        self.flip = chart.kind == "hbar"
        self.tracks: list[Track] = chart.tracks
        self.area = (0.0, 0.0, 0.0, 0.0)  # left, top, right and bottom of the axes
        self.marks: list[tuple[str, tuple[float, ...], Track, int]] = []
        self.sides: dict[str, Values] = {}
        self.fits = False
        self._near: Nearest | None = None
        full = chart.full_range()
        self.begin, self.end = chart.view or full
        self.pointwise = chart.kind == "scatter" or any(track.own for track in self.tracks)
        self._layout(box)

    # -- places ----------------------------------------------------------------------------

    def _layout(self, box: tuple[float, float, float, float]) -> None:
        chart, sheet = self.chart, self.sheet
        left, top, right, bottom = box
        line, px = sheet.line, sheet.px
        beside, under = (chart.x_label, chart.y_label) if self.flip else (chart.y_label, chart.x_label)
        top += line // 2
        base = round(bottom - line - px(8) - (line + 4 if under else 0))
        if base - top < 30:
            return
        self.spread = {track.name: self._visible(track) for track in self.tracks}
        room = (right - left) if self.flip else (base - top)
        self._measure(max(1, min(5, int(room / (line * (4 if self.flip else 1.6))))))
        side = self._side_labels(base - top, right - left)
        wide = max((sheet.measure(text) for _place, text in side), default=0)
        inner_left = round(left + wide + px(10) + (line + 6 if beside else 0))
        inner_right = right - self._right_room()
        if inner_right - inner_left < 30:
            return
        self.fits = True
        self.area = (inner_left, top, inner_right, base)
        if beside:
            sheet.add("frame", Text(left + line / 2, (top + base) / 2, sheet.fit(beside, base - top + line), sheet.muted, angle=90))
        if under:
            sheet.add("frame", Text((inner_left + inner_right) / 2, bottom, sheet.fit(under, inner_right - inner_left), sheet.muted, "s"))
        self._side_axis(side)
        self._floor_axis()
        self._bands()
        self._draw_marks()
        self._references()

    def _visible(self, track: Track) -> tuple[int, int]:
        """The indexes of a track that lie in the view, without neighbours."""
        if track.mark == "point":
            return 0, len(track.values)
        slack = (self.end - self.begin) * 1e-9
        return bisect_left(track.xs, self.begin - slack), bisect_right(track.xs, self.end + slack)

    def along(self, value: float) -> float:
        left, top, right, base = self.area
        part = (value - self.begin) / (self.end - self.begin)
        return top + part * (base - top) if self.flip else left + part * (right - left)

    def across(self, value: float, axis: str = "left") -> float:
        left, top, right, base = self.area
        part = self.sides.get(axis, self.sides["left"]).part(value)
        part = min(50.0, max(-50.0, part))  # far outside is as good as outside, and Tk's coordinates have limits
        return left + part * (right - left) if self.flip else base - part * (base - top)

    def unit(self, x: float, y: float) -> float:
        """The position on the label axis under a pixel."""
        left, top, right, base = self.area
        part = (y - top) / (base - top) if self.flip else (x - left) / (right - left)
        return self.begin + part * (self.end - self.begin)

    def value_at(self, y: float) -> float:
        """The value of the left axis at a height."""
        _left, top, _right, base = self.area
        side = self.sides["left"]
        part = (base - y) / (base - top)
        if side.log:
            return 10 ** (math.log10(side.low) + part * (math.log10(side.high) - math.log10(side.low)))
        return side.low + part * (side.high - side.low)

    @property
    def length(self) -> float:
        left, top, right, base = self.area
        return base - top if self.flip else right - left

    def point(self, along: float, across: float) -> Point:
        return (across, along) if self.flip else (along, across)

    def inside(self, x: float, y: float) -> bool:
        left, top, right, base = self.area
        return self.fits and left - SLIP <= x <= right + SLIP and top - SLIP <= y <= base + SLIP

    # -- value axes ------------------------------------------------------------------------

    def _measure(self, target: int) -> None:
        for axis in ("left", "right"):
            tracks = [track for track in self.tracks if track.axis == axis]
            if tracks or axis == "left":
                self.sides[axis] = self._range(axis, tracks, target)

    def _range(self, axis: str, tracks: list[Track], target: int) -> Values:
        chart = self.chart
        settings = chart.axes["y" if axis == "left" else "y2"]
        log = settings.log
        found: list[tuple[float, float]] = []
        for track in tracks:
            paired = track.stacked or track.mark == "candle"
            for values in (track.lows, track.highs) if paired else (track.values,):
                part = self._extent_in_view(track, values, track.whole or track.stacked, log)
                if part:
                    found.append(part)
        for low, high in chart.reference_values("y" if axis == "left" else "y2"):
            if not log or low > 0:
                found.append((low, high))
        low, high = (min(low for low, _high in found), max(high for _low, high in found)) if found else (1.0, 10.0) if log else (0.0, 1.0)
        zero = settings.zero if settings.zero is not None else not all(track.mark in ("candle", "point", "box") for track in tracks) and chart.kind != "scatter"
        if zero and not log:
            low, high = min(0.0, low), max(0.0, high)
        view = chart.view_y if axis == "left" else None
        least, most = view or (settings.minimum, settings.maximum)
        if chart.share and axis == "left":
            low, high = (-100.0 if low < 0 else 0.0), (100.0 if high > 0 else 0.0)
        if log:
            if any(track.mark == "bar" for track in tracks):
                low *= 0.9  # the axis starts below the smallest bar, or that would have no height
            low = least if least is not None else log_floor(low)
            high = most if most is not None else log_ceil(high)
            if high <= low:
                low, high = (low / 10, low) if most is not None and least is None else (low, low * 10)
            ticks = log_ticks(low, high, target)
        else:
            low, high = least if least is not None else low, most if most is not None else high
            if high <= low:
                low, high = (low, low + (abs(low) * 0.1 or 1.0)) if most is None or least is not None else (high - (abs(high) * 0.1 or 1.0), high)
            ticks = nice_ticks(low, high, target)
            low, high = low if least is not None else ticks[0], high if most is not None else ticks[-1]
            if least is not None or most is not None:
                ticks = ticks_inside(low, high, target)
        return Values(low, high, ticks, self._texts(ticks, settings.format, axis), log)

    def _extent_in_view(self, track: Track, values: list[Any], whole: bool, log: bool) -> tuple[float, float] | None:
        first, last = self.spread[track.name]
        if track.mark == "point" and self.chart.view is not None:
            slack = (self.end - self.begin) * 1e-9
            values = [value for x, value in zip(track.xs, values) if self.begin - slack <= x <= self.end + slack]
        found = extent(values, first, last, whole, log)
        if track.mark not in ("line", "area"):
            return found
        ends = [found] if found else []
        for before, edge in ((first - 1, self.begin), (last - 1, self.end)):  # where the line crosses the ends of the view
            if 0 <= before < len(values) - 1 and values[before] is not None and values[before + 1] is not None:
                x1, x2 = track.xs[before], track.xs[before + 1]
                value = values[before] + (values[before + 1] - values[before]) * (edge - x1) / ((x2 - x1) or 1.0)
                if value > 0 or not log:
                    ends.append((value, value))
        return (min(low for low, _high in ends), max(high for _low, high in ends)) if ends else None

    def _texts(self, ticks: Sequence[float], custom: Any, axis: str) -> list[str]:
        if custom is not None:
            return [str(custom(tick)) for tick in ticks]
        texts = tick_labels(ticks)
        return [f"{text}%" for text in texts] if self.chart.share and axis == "left" else texts

    def text(self, value: float, axis: str = "left") -> str:
        """A value the way its axis writes numbers."""
        custom = self.chart.axes["y" if axis == "left" else "y2"].format
        return str(custom(value)) if custom is not None else shown(value)

    def _right_room(self) -> int:
        """The width of what stands right of the axes: a second axis, or half of the last label."""
        sheet = self.sheet
        room = 0
        if "right" in self.sides:
            room = max((sheet.measure(text) for text in self.sides["right"].texts), default=0) + sheet.px(10)
            if self.chart.y2_label:
                room += sheet.line + 6
        elif self.flip and self.sides["left"].texts:
            room = sheet.measure(self.sides["left"].texts[-1]) // 2
        return room

    def _side_labels(self, height: float, width: float) -> list[tuple[float, str]]:
        """What stands left of the axes: values, or the names of horizontal bars, each with its position on that axis."""
        if not self.flip:
            side = self.sides["left"]
            kept = apart([(side.part(tick) * height, self.sheet.line) for tick in side.ticks], 1)
            return [(side.ticks[number], side.texts[number]) for number in kept]
        slot = height / (self.end - self.begin)
        return self._names(slot, min(width * 0.38, self.sheet.px(220)))

    def _names(self, slot: float, most: float) -> list[tuple[float, str]]:
        """The labels that have room below each other, cut to ``most`` pixels."""
        step = max(1, math.ceil((self.sheet.line + 2) / slot))
        first, last = math.ceil(self.begin), math.floor(self.end)
        return [(index, self.sheet.fit(self.chart.label_at(index), most)) for index in range(first, last + 1)
                if index % step == 0 and 0 <= index < self.chart.count]

    def _side_axis(self, labels: list[tuple[float, str]]) -> None:
        sheet, (left, top, right, base) = self.sheet, self.area
        for place, text in labels:
            y = round(self.along(place) if self.flip else self.across(place))
            sheet.add("axis", Text(left - sheet.px(10), y, text, sheet.muted, "e"))
            if not self.flip:
                self._grid_line(place, y)
        if "right" in self.sides:
            side = self.sides["right"]
            for number in apart([(self.across(tick, "right"), sheet.line) for tick in side.ticks], 1):
                sheet.add("axis", Text(right + sheet.px(10), round(self.across(side.ticks[number], "right")), side.texts[number], sheet.muted, "w"))
            if self.chart.y2_label:
                x = right + self._right_room() - sheet.line / 2
                sheet.add("frame", Text(x, (top + base) / 2, sheet.fit(self.chart.y2_label, base - top + sheet.line), sheet.muted, angle=90))

    def _grid_line(self, tick: float, place: int) -> None:
        left, top, right, base = self.area
        if self.chart.grid_lines and (tick or self.sides["left"].log):
            ends = (place, top, place, base) if self.flip else (left, place, right, place)
            self.sheet.add("grid", Rule(*ends, self.sheet.rule, tag="grid"))

    # -- the axis along the bottom ---------------------------------------------------------

    def _floor_axis(self) -> None:
        sheet, (left, _top, right, base) = self.sheet, self.area
        if self.flip:
            side = self.sides["left"]
            places = [self.across(tick) for tick in side.ticks]
            texts = side.texts
            for tick, place in zip(side.ticks, places):
                self._grid_line(tick, round(place))
        else:
            places, texts = self._ticks_along()
        widest = right - left
        texts = [sheet.fit(text, widest) for text in texts]
        sizes = [sheet.measure(text) for text in texts]
        edge = sheet.width - 2
        centres = [min(max(place, 2 + size / 2), edge - size / 2) for place, size in zip(places, sizes)]
        for number in apart(list(zip(centres, sizes)), sheet.px(8)):
            sheet.add("axis", Text(centres[number], base + sheet.px(8), texts[number], sheet.muted, "n"))

    def _ticks_along(self) -> tuple[list[float], list[str]]:
        chart, sheet = self.chart, self.sheet
        custom = chart.axes["x"].format
        if chart.scale == "category":
            slot = self.length / (self.end - self.begin)
            step = max(1, math.ceil(sheet.px(14) / slot))
            first, last = max(0, math.ceil(self.begin)), min(chart.count - 1, math.floor(self.end))
            shown_ones = [index for index in range(first, last + 1) if index % step == 0]
            texts = {index: chart.label_at(index) for index in shown_ones}
            widest = max((sheet.measure(sheet.fit(text, self.length)) for text in texts.values()), default=0)
            more = step * max(1, math.ceil((widest + sheet.px(8)) / (slot * step)))
            kept = [index for index in shown_ones if index % more == 0] or shown_ones[:1]
            return [self.along(index) for index in kept], [str(custom(texts[index])) if custom else texts[index] for index in kept]
        target = max(1, int(self.length / sheet.px(60)))
        if chart.scale == "time":
            pairs = time_ticks(self.begin, self.end, target, chart.zone)
            ticks = [tick for tick, _text in pairs]
            texts_ = [str(custom(chart.moment(tick))) for tick in ticks] if custom else [text for _tick, text in pairs]
            return [self.along(tick) for tick in ticks], texts_
        ticks = ticks_inside(self.begin, self.end, target)
        return [self.along(tick) for tick in ticks], [str(custom(tick)) for tick in ticks] if custom else tick_labels(ticks)

    # -- marks -----------------------------------------------------------------------------

    def _draw_marks(self) -> None:
        sheet, (left, top, right, base) = self.sheet, self.area
        by_mark = {mark: [track for track in self.tracks if track.mark == mark] for mark in ("area", "bar", "candle", "line", "point")}
        side = self.sides["left"]
        start = side.low if side.log or side.low > 0 else min(side.high, 0.0)
        zero = round(self.across(start))
        axis = Rule(zero, top, zero, base, sheet.axis, tag="axis") if self.flip else Rule(left, zero, right, zero, sheet.axis, tag="axis")
        bare = self.chart.kind in ("candlestick", "boxplot") or (self.chart.kind == "scatter" and side.low < 0 < side.high)
        if bare:
            axis = Rule(left, base, right, base, sheet.axis, tag="axis")
        self._areas(by_mark["area"])
        if by_mark["bar"]:
            self._bars(by_mark["bar"])
            sheet.add("marks", axis)
        else:
            sheet.add("marks", axis)
        for track in by_mark["candle"]:
            self._candles(track)
        self._lines(by_mark["line"])
        self._points(by_mark["point"])

    def _colour(self, track: Track) -> str:
        return self.sheet.shade(track.number, track.colour)

    def _start(self, axis: str) -> float:
        """The value bars and areas stand on: zero, or the end of the axis nearest to it."""
        side = self.sides.get(axis, self.sides["left"])
        return side.low if side.log else min(max(0.0, side.low), side.high)

    @property
    def _pixel(self) -> float:
        return (self.end - self.begin) / self.length

    def _runs(self, track: Track, values: list[Any], whole: bool) -> list[list[tuple[int, float, float]]]:
        """The points of a line in view and one more on each side; fewer when there are more than pixels. A logarithmic axis
        can only show those above zero, so the others are gaps."""
        if self.sides.get(track.axis, self.sides["left"]).log:
            values, whole = [value if value is not None and value > 0 else None for value in values], False
        first, last = self.spread[track.name]
        first, last = max(0, first - 1), min(len(values), last + 1)
        count = math.ceil(self.length)
        if last - first > 3 * count:
            return thin_runs(track.xs, values, first, last, whole, self.begin, self._pixel, count)
        return runs_of(track.xs, values, first, last)

    def _bars(self, tracks: list[Track]) -> None:
        """Bars with a rounded end, side by side or on top of each other."""
        sheet, px = self.sheet, self.sheet.px
        stacked = [track for track in tracks if track.stacked]
        groups = 1 if stacked else len(tracks)
        slot = self.chart.spacing / self._pixel
        fill = 1.0 if self.chart.kind == "histogram" else 0.7
        cap = math.inf if self.chart.kind == "histogram" else px(28 if self.flip else 40)
        self.each = max(1.0, min(slot * fill / groups, cap))
        self.gap = px(2) if self.each >= px(5) else 0
        self.groups = groups
        first, last = self.spread[tracks[0].name]
        dense = slot < 1.5
        if stacked and dense:
            spans = list(columns(tracks[0].xs, first, last, self.begin, self._pixel, math.ceil(self.length)))
            chosen = sorted({*largest(self._edge(stacked, "highs", max), spans), *largest(self._edge(stacked, "lows", min), spans)})
        tops = self._outermost(stacked)
        for place, track in enumerate(tracks):
            colour = self._colour(track)
            if dense and not stacked:
                chosen = largest(track.values, columns(track.xs, first, last, self.begin, self._pixel, math.ceil(self.length)))
            elif not dense:
                chosen = list(range(first, last))
            for index in chosen:
                value = track.values[index]
                if value is None or (stacked and not value) or (self.sides[track.axis].log and value <= 0):
                    continue
                box = self._bar_box(track, 0 if stacked else place, index)
                if box is None:
                    continue
                outer = not stacked or (track.highs[index] >= tops[0][index] if value > 0 else track.lows[index] <= tops[1][index])
                ends = (("right", "left") if self.flip else ("top", "bottom"))[value < 0] if outer else ""
                thick = box[3] - box[1] if self.flip else box[2] - box[0]
                sheet.add("marks", Block(*box, colour, ends, min(px(4), thick / 2), tag="bar"))
                self.marks.append(("box", box, track, index))

    @staticmethod
    def _edge(tracks: list[Track], name: str, choose: Any) -> list[float]:
        return [choose(column) for column in zip(*(getattr(track, name) for track in tracks))]

    def _outermost(self, tracks: list[Track]) -> tuple[list[float], list[float]]:
        """The ends of the piles at each index in view: the part that reaches there gets the round corners."""
        if not tracks:
            return [], []
        first, last = self.spread[tracks[0].name]
        skipped = [0.0] * first
        return (skipped + [max(column) for column in zip(*(track.highs[first:last] for track in tracks))],
                skipped + [min(column) for column in zip(*(track.lows[first:last] for track in tracks))])

    def _bar_box(self, track: Track, place: int, index: int) -> tuple[int, int, int, int] | None:
        """Left, top, right and bottom of a bar in whole pixels, or None when it is out of view."""
        left, top, right, base = self.area
        low_end, high_end = (top, base) if self.flip else (left, right)
        edges = self.chart.edges
        if edges is not None:  # a histogram: from limit to limit
            begin, end = self.along(edges[index]), self.along(edges[index + 1])
            each = (end - begin) / self.groups
            thin = self.gap if each >= self.sheet.px(4) else 0
            a = begin + each * place + thin / 2
            start, stop = round(a), max(round(a) + 1, round(a + each - thin))
        else:
            centre = self.along(track.xs[index])
            start = round(centre - self.each * self.groups / 2 + self.each * place + self.gap / 2)
            stop = start + max(1, int(self.each) - self.gap)
        start, stop = max(start, round(low_end)), min(stop, round(high_end))
        if stop <= start:
            return None
        value = track.values[index]
        side = self.sides.get(track.axis, self.sides["left"])
        if track.stacked:
            near, far = (track.lows[index], track.highs[index]) if value >= 0 else (track.highs[index], track.lows[index])
        else:
            near, far = self._start(track.axis), value
        if track.stacked and (max(near, far) < side.low or min(near, far) > side.high):
            return None
        near, far = (min(side.high, max(side.low, edge)) for edge in (near, far))
        a, b = round(self.across(near, track.axis)), round(self.across(far, track.axis))
        if track.stacked and abs(b - a) > 3 * self.gap and near != self._start(track.axis):
            a += self.gap if b > a else -self.gap  # the background shows between two parts
        a, b = min(a, b), max(a, b)
        if a == b:
            if near == far and value != near and not track.stacked:
                return None  # all of it lies beyond the end of the axis
            b = a + 1
            if not self.flip and value >= 0:
                a, b = a - 1, b - 1
        return (a, start, b, stop) if self.flip else (start, a, stop, b)

    def _candles(self, track: Track) -> None:
        """A line from the lowest to the highest price and a body from the first to the last: hollow when the price rose."""
        sheet, colours, px = self.sheet, self.sheet.colours, self.sheet.px
        slot = self.chart.spacing / self._pixel
        body = max(1, int(min(slot * 0.64, px(14))))
        body += 1 - body % 2  # odd, so that the line is in the middle
        first, last = self.spread[track.name]
        left, top, right, base = self.area
        dense = slot < 3
        spans = columns(track.xs, first, last, self.begin, self._pixel * 2, math.ceil(self.length / 2)) if dense else ((at, at + 1) for at in range(first, last))
        for begin, end in spans:
            there = [at for at in range(begin, end) if track.values[at] is not None]
            if not there:
                continue
            begun, ended = track.opens[there[0]], track.closes[there[-1]]
            low, high = min(track.lows[at] for at in there), max(track.highs[at] for at in there)
            side = self.sides[track.axis]
            if high < side.low or low > side.high:
                continue
            rose = ended >= begun
            colour = colours["success"] if rose else colours["danger"]
            x = round(self.along(track.xs[there[0]]))
            if not left <= x <= right:
                continue
            up, down, one, two = (round(min(base, max(top, self.across(price, track.axis)))) for price in (high, low, max(begun, ended), min(begun, ended)))
            width = px(1)
            sheet.add("marks", Rule(x, up, x, max(down, up + 1), colour, width, tag="wick"))
            reach = body // 2
            if body >= 3:
                box = max(round(left), x - reach), one, min(round(right), x + reach + 1), max(two, one + 1)
                hollow = rose and body >= 5 and box[3] - box[1] > 2
                sheet.add("marks", Block(*box, sheet.back if hollow else colour, border=colour if hollow else "", tag="candle"))
            self.marks.append(("candle", (x - max(reach, 3), up, x + max(reach, 3), max(down, up + 1)), track, there[0]))

    def _areas(self, tracks: list[Track]) -> None:
        sheet, edges = self.sheet, []
        for track in tracks:
            colour, start = self._colour(track), self._start(track.axis)
            opacity = 0.42 if track.stacked and len(tracks) > 1 else 0.25
            if track.stacked:
                outer = [low if (value or 0) < 0 else high for value, low, high in zip(track.values, track.lows, track.highs)]
                tops, bottoms = self._runs(track, track.highs, True), self._runs(track, track.lows, True)
            else:
                outer = track.values
                tops = self._runs(track, track.values, track.whole)
                bottoms = [[(index, x, start) for index, x, _value in run] for run in tops]
            runs = []
            for upper, lower in zip(tops, bottoms):
                high = clamp_edge([(self.along(x), self.across(value, track.axis)) for _index, x, value in upper], self.area)
                low = clamp_edge([(self.along(x), self.across(value, track.axis)) for _index, x, value in lower], self.area)
                if len(high) > 1 and len(low) > 1:
                    runs.append(_ribbon(high, low))
            if runs:
                sheet.add("marks", Ribbon(tuple(runs), colour, opacity))
            edges.append((track, colour, outer))
        for track, colour, outer in edges:
            self._line(track, colour, outer, track.stacked or track.whole)

    def _lines(self, tracks: list[Track]) -> None:
        """Two pixel lines over a fading area. Points are marked when they are not too close to each other."""
        shaded = (len(self.tracks) == 1 if self.chart.area is None else self.chart.area) and self.chart.kind == "line"
        for track in tracks if shaded else ():
            runs = [clamp_edge([(self.along(x), self.across(value, track.axis)) for _index, x, value in run], self.area)
                    for run in self._runs(track, track.values, track.whole)]
            long = tuple(tuple(run) for run in runs if len(run) > 1)
            if long:
                self.sheet.add("marks", Fade(long, self.across(self._start(track.axis), track.axis), self._colour(track), 0.22 if len(tracks) == 1 else 0.12))
        parts = [self._line(track, self._colour(track), track.values, track.whole, add=False) for track in tracks]
        for paths, _dots in parts:
            self.sheet.add("marks", *paths)
        for _paths, dots in parts:
            self.sheet.add("marks", *dots)

    def _line(self, track: Track, colour: str, values: list[Any], whole: bool, add: bool = True) -> tuple[list[Path], list[Disc]]:
        sheet = self.sheet
        paths, dots = [], []
        first, last = self.spread[track.name]
        roomy = self.length / max(1, last - first) >= sheet.px(18) and not (track.mark == "area" and len(self.tracks) > 1)
        for run in self._runs(track, values, whole):
            places = [self.point(self.along(x), self.across(value, track.axis)) for _index, x, value in run]
            for part in clip_run(places, self.area) if len(places) > 1 else ():
                paths.append(Path(tuple(part), colour, sheet.px(2)))
            for (index, _x, _value), place in zip(run, places):
                if self.inside(*place) and track.values[index] is not None:
                    self.marks.append(("point", place, track, index))
                    if roomy or len(run) == 1:
                        dots.append(self._dot(*place, colour, minor=len(run) > 1))
        if add:
            sheet.add("marks", *paths, *dots)
        return paths, dots

    def _dot(self, x: float, y: float, colour: str, size: int = 9, minor: bool = False, tag: str = "dot") -> Disc:
        """A point with a rim in the colour of the background."""
        return Disc(x, y, self.sheet.px(size) | 1, colour, self.sheet.back, self.sheet.px(3) / 2, minor, tag)

    def _points(self, tracks: list[Track]) -> None:
        """Points, bubbles when they have sizes, or one picture when there are very many."""
        sheet, (left, top, right, base) = self.sheet, self.area
        largest_size = max((size for track in tracks for size in track.sizes or () if size is not None), default=0.0)
        placed = []
        slack = (self.end - self.begin) * 1e-9
        for track in tracks:
            log = self.sides[track.axis].log
            if log:
                spots = [(self.along(x), self.across(value, track.axis), index) for index, (x, value) in enumerate(zip(track.xs, track.values))
                         if value is not None and self.begin - slack <= x <= self.end + slack and value > 0]
            else:  # written out: with very many points the calls would take most of the time
                side, begin, end = self.sides[track.axis], self.begin, self.end
                wide, tall = (right - left) / (end - begin), (base - top) / (side.high - side.low)
                spots = [(left + (x - begin) * wide, base - (value - side.low) * tall, index) for index, (x, value) in enumerate(zip(track.xs, track.values))
                         if value is not None and begin - slack <= x <= end + slack]
            placed.append((track, [spot for spot in spots if top - SLIP <= spot[1] <= base + SLIP]))
        self._placed = placed
        if sum(len(spots) for _track, spots in placed) > CROWDED:
            for track, spots in placed:
                self._cloud(track, spots)
            return
        bubbles = []
        for track, spots in placed:
            colour = self._colour(track)
            for x, y, index in spots:
                size = track.sizes[index] if track.sizes else None
                across = sheet.px(9) | 1
                if size is not None and largest_size > 0:
                    across = max(sheet.px(6), round(sheet.px(52) * math.sqrt(size / largest_size)))
                bubbles.append((-across, x, y, colour, track, index, size is not None))
        for negative, x, y, colour, track, index, sized in sorted(bubbles, key=lambda bubble: bubble[0]):  # large ones at the back
            if sized:
                sheet.add("marks", Disc(x, y, -negative, sheet.blend(sheet.back, colour, 0.45), colour, sheet.px(3) / 2, tag="bubble"))
            else:
                sheet.add("marks", self._dot(x, y, colour))
            self.marks.append(("point", (x, y), track, index))

    def _cloud(self, track: Track, spots: list[tuple[float, float, int]]) -> None:
        if not spots:
            return
        left, top, right, base = (round(edge) for edge in self.area)
        colour, reach = self._colour(track), max(1, self.sheet.px(1))
        places = [(int(x) - left + reach, int(y) - top + reach) for x, y, _index in spots]
        wide, high = right - left + 2 * reach + 1, base - top + 2 * reach + 1
        few = places[::max(1, len(places) // 700)]
        dot = 2 * reach + 1

        def quick() -> list[Block]:
            return [Block(left + x - 2 * reach, top + y - 2 * reach, left + x - 2 * reach + dot, top + y - 2 * reach + dot, colour, tag="cloud") for x, y in few]

        ink = paint.rgb(self.sheet.widget, colour)
        self.sheet.add("marks", Picture(left - reach, top - reach, wide, high, ("cloud", hash(tuple(places)), colour, wide, high),
                                        lambda: cloud_png(wide, high, places, ink, reach, HAZE), quick, tag="cloud"))

    # -- references ------------------------------------------------------------------------

    def _bands(self) -> None:
        sheet, (left, top, right, base) = self.sheet, self.area
        for mark in self.chart.references:
            if mark.high is None:
                continue
            ends = self._reference_place(mark, mark.low), self._reference_place(mark, mark.high)
            a, b = min(ends), max(ends)
            flat = (mark.axis != "x") != self.flip
            low, high = (top, base) if flat else (left, right)
            a, b = max(low, a), min(high, b)
            if b <= a:
                continue
            fill = sheet.blend(sheet.back, self._reference_colour(mark), 0.12)
            box = (left, round(a), right, round(b)) if flat else (round(a), top, round(b), base)
            sheet.add("bands", Block(*(round(edge) for edge in box), fill, tag="band"))

    def _reference_place(self, mark: Any, value: float) -> float:
        if mark.axis == "x":
            return self.along(value)
        return self.across(value, "right" if mark.axis == "y2" else "left")

    def _reference_colour(self, mark: Any) -> str:
        return self.sheet.colours.get(mark.colour, mark.colour) if mark.colour else self.sheet.muted

    def _references(self) -> None:
        """Dashed lines, and a label for each line and band at the first free place along it."""
        sheet, (left, top, right, base) = self.sheet, self.area
        px, taken = sheet.px, []
        for mark in self.chart.references:
            flat = (mark.axis != "x") != self.flip
            low, high = (top, base) if flat else (left, right)
            at = self._reference_place(mark, mark.low if mark.high is None else mark.high if flat else mark.low)
            if mark.high is None:
                if not low <= at <= high:
                    continue
                ends = (left, at, right, at) if flat else (at, top, at, base)
                sheet.add("notes", Rule(*ends, self._reference_colour(mark), max(1, sheet.px(3) // 2), dash=True, tag="reference"))
            elif flat:
                other = self._reference_place(mark, mark.low)
                if max(at, other) < low or min(at, other) > high:
                    continue
                at = max(low, min(at, other))
            else:
                other = self._reference_place(mark, mark.high)
                if max(at, other) < low or min(at, other) > high:
                    continue
                at = max(low, min(at, other))
            text = sheet.fit(mark.label, (right - left) * 0.6)
            if not text:
                continue
            wide, tall = sheet.measure(text) + px(6), sheet.line + 2
            band = mark.high is not None
            if flat:
                rows = [at + 3] if band else [at - tall - 2, at + 3]
                places = [(x, y) for x in (right - wide - px(4), left + px(4), (left + right - wide) / 2) for y in rows]
            else:
                sides = [at + 3] if band else [at + 3, at - wide - 3]
                places = [(x, y) for y in (top + 2, top + tall + 4, base - tall - 4) for x in sides]
            free = []
            for x, y in places:
                box = (x, y, x + wide, y + tall)
                if x < left or y < top - tall or x + wide > right + 1 or y + tall > base:
                    continue
                if not any(box[0] < other[2] and other[0] < box[2] and box[1] < other[3] and other[1] < box[3] for other in taken):
                    free.append(box)
            if not free:
                continue  # the line stays without its label rather than under another one
            clear = next((box for box in free if not self._covers(box)), None)
            box = clear or free[0]
            taken.append(box)
            if clear:  # a ground of its own, but only where that hides no data
                back = sheet.blend(sheet.back, self._reference_colour(mark), 0.12) if band else sheet.back
                sheet.add("notes", Block(*(round(edge) for edge in box), back, "all", px(4)))
            sheet.add("notes", Text((box[0] + box[2]) / 2, (box[1] + box[3]) / 2, text, sheet.colours["text"], factor=0.85, tag="note"))

    def _covers(self, box: tuple[float, float, float, float]) -> bool:
        """Whether a line or a point of the data runs through a box."""
        return any(isinstance(part, Path) and clip_run(part.points, box) or isinstance(part, Disc)
                   and box[0] - 5 < part.x < box[2] + 5 and box[1] - 5 < part.y < box[3] + 5 for part in self.sheet.layers["marks"])

    # -- what lies where -------------------------------------------------------------------

    @property
    def nearest(self) -> Nearest:
        """The index of every point on screen; made when the pointer first asks for it."""
        if self._near is None:
            points: list[tuple[float, float, Spot]] = []
            for track in self.tracks:
                if track.mark == "point":
                    points += [(x, y, Spot(index, track.name)) for t, spots in self._placed if t is track for x, y, index in spots]
                else:
                    points += [(place[0], place[1], Spot(index, t.name)) for _shape, place, t, index in self.marks if t is track]
            self._near = Nearest(points)
        return self._near

    def _track(self, name: str) -> Track | None:
        return next((track for track in self.tracks if track.name == name), None)

    def find(self, x: float, y: float) -> Spot | None:
        if not self.inside(x, y):
            return None
        if self.pointwise:
            found = self.nearest.find(x, y, self.sheet.px(REACH) * 1.5)
            return found if isinstance(found, Spot) else None
        index = closest(self.tracks[0].xs, self.unit(x, y)) if self.tracks else None
        if self.chart.edges is not None:
            index = min(len(self.chart.edges) - 2, max(0, bisect_right(self.chart.edges, self.unit(x, y)) - 1))
        if index is None or not self.begin - 1e-9 <= self.tracks[0].xs[index] <= self.end + 1e-9 and self.chart.edges is None:
            return None
        first, last = self.spread[self.tracks[0].name]
        if last - first > self.length:
            index = self._drawn_at(x, y, index)
        return Spot(index) if any(track.values[index] is not None for track in self.tracks) else None

    def _drawn_at(self, x: float, y: float, index: int) -> int:
        """With more values than pixels only some are drawn: the index of the one that is seen at a place, else ``index``."""
        along, across = (y, x) if self.flip else (x, y)
        best = (math.inf, math.inf)
        for _shape, place, _track, at in self.marks:
            x0, y0, x1, y1 = place if len(place) == 4 else (*place, *place)
            a0, a1, c0, c1 = (y0, y1, x0, x1) if self.flip else (x0, x1, y0, y1)
            aside = max(a0 - along, along - a1, 0.0)
            away = max(c0 - across, across - c1, 0.0), aside
            if aside <= 1 and away < best:
                best, index = away, at
        return index

    def values(self, spot: Spot) -> tuple[str, list[tuple[str, Any, str]]]:
        """The label of a spot, and the name, value and colour of every series that has one there."""
        tracks = [track for track in self.tracks if not spot.track or track.name == spot.track]
        label = self.chart.position_text(tracks[0], spot.index) if tracks else ""
        return label, [(track.name, track.values[spot.index], self._colour(track)) for track in tracks if track.values[spot.index] is not None]

    def tip(self, spot: Spot) -> tuple[str, list[Row]]:
        label, values = self.values(spot)
        rows: list[Row] = []
        for name, value, colour in values:
            track = self._track(name)
            assert track is not None
            if track.mark == "candle":
                ink = self.sheet.colours["success" if value[3] >= value[0] else "danger"]
                rows += [(ink if number == 0 else "", part, self.text(price, track.axis)) for number, (part, price) in enumerate(zip(("Open", "High", "Low", "Close"), value))]
            elif spot.track:
                rows.append(("", self.chart.x_label or "x", label))
                rows.append(("", self.chart.y_label or "y", self.text(value, track.axis)))
                size = track.sizes[spot.index] if track.sizes else None
                if size is not None:
                    rows.append(("", "Size", shown(size)))
                return name, [(colour, *rows[0][1:]), *rows[1:]]
            elif self.chart.share and track.stacked:
                rows.append((colour, name, f"{shown(value)} ({abs(track.highs[spot.index] - track.lows[spot.index]):.0f}%)"))
            else:
                rows.append((colour, name, self.text(value, track.axis)))
        return label, rows

    def place(self, spot: Spot) -> Point:
        """Where the pointer would be for this spot."""
        left, top, right, base = self.area
        tracks = [track for track in self.tracks if (not spot.track or track.name == spot.track) and track.values[spot.index] is not None]
        if not tracks:
            return (left + right) / 2, (top + base) / 2
        track = tracks[0]
        value = track.values[spot.index]
        end = value[3] if track.mark == "candle" else value if not track.stacked else track.lows[spot.index] if value < 0 else track.highs[spot.index]
        across = self.across(end, track.axis)
        x, y = self.point(self.along(track.xs[spot.index]), across)
        return min(right, max(left, x)), min(base, max(top, y))

    def step(self, spot: Spot | None, delta: int, turn: int = 0) -> Spot | None:
        """The next spot that has a value and is in view, ``delta`` further; ``turn`` goes to another series of a scatter chart."""
        tracks = [track for track in self.tracks if len(track.values)]
        if not tracks:
            return None
        at = next((number for number, track in enumerate(tracks) if spot and track.name == spot.track), 0)
        track = tracks[(at + turn) % len(tracks)]
        index = spot.index if spot is not None and not turn else -1 if delta >= 0 else len(track.values)
        delta = delta or 1
        checked = tracks if not self.pointwise else [track]
        index += delta
        while 0 <= index < len(track.values):
            inside = self.begin - 1e-9 <= track.xs[index] <= self.end + 1e-9
            if inside and any(other.values[index] is not None for other in checked):
                return Spot(index, track.name if self.pointwise else "")
            index += delta
        return spot

    def mark(self, spot: Spot) -> tuple[list[Any], list[Any]]:
        """What points out a spot: parts for behind the chart and parts for the front."""
        sheet, (left, top, right, base) = self.sheet, self.area
        tracks = [track for track in self.tracks if (not spot.track or track.name == spot.track) and track.values[spot.index] is not None]
        if not tracks:
            return [], []
        behind: list[Any] = []
        middle = self.along(tracks[0].xs[spot.index])
        if any(track.mark == "bar" for track in self.tracks) and not spot.track:
            if self.chart.edges is not None:
                a, b = self.along(self.chart.edges[spot.index]), self.along(self.chart.edges[spot.index + 1])
            else:
                half = max(1.0, self.chart.spacing / self._pixel / 2)
                a, b = middle - half, middle + half
            low, high = (top, base) if self.flip else (left, right)
            a, b = round(max(low, a)), round(min(high, b))
            box = (left, a, right, b) if self.flip else (a, top, b, base)
            behind.append(Block(*(round(edge) for edge in box), sheet.blend(sheet.back, sheet.colours["text"], 0.05)))
        elif not spot.track:
            behind.append(Rule(middle, top, middle, base, sheet.axis))
        front: list[Any] = []
        for track in tracks:
            if track.mark in ("bar", "candle"):
                continue
            value = track.values[spot.index]
            if track.stacked:
                value = track.lows[spot.index] if value < 0 else track.highs[spot.index]
            place = self.point(middle, self.across(value, track.axis))
            if not self.inside(*place):
                continue
            size = 13
            if track.sizes and track.sizes[spot.index] is not None:
                front.append(Disc(*place, sheet.px(9) | 1, sheet.back, self._colour(track), sheet.px(2)))
            else:
                front.append(self._dot(*place, self._colour(track), size))
        return behind, front

    def pick(self, x: float, y: float) -> Hit | None:
        """The mark right under a place."""
        if not self.inside(x, y):
            return None
        reach = self.sheet.px(REACH)
        if self.pointwise:
            spot = self.nearest.find(x, y, reach)
            track = self._track(spot.track) if spot else None
            return self._hit("point", self.place(spot), track, spot.index) if spot and track else None
        spot = self.find(x, y)
        if spot is None:
            return None
        index, best = spot.index, None
        for track in reversed(self.tracks):
            value = track.values[index]
            if value is None:
                continue
            if track.mark in ("bar", "candle"):
                bars = [other for other in self.tracks if other.mark == "bar"]
                box: tuple[float, ...] | None
                if track.mark == "bar":
                    if (track.stacked and not value) or (self.sides[track.axis].log and value <= 0):
                        continue
                    box = self._bar_box(track, 0 if track.stacked else bars.index(track), index)
                else:
                    box = next((place for shape, place, t, at in self.marks if shape == "candle" and t is track and at == index), None)
                if box and box[0] <= x <= box[2] and box[1] <= y <= box[3]:
                    return best[1] if best else self._hit("box", box, track, index)
                continue
            edge = value if not track.stacked else track.lows[index] if value < 0 else track.highs[index]
            place = self.point(self.along(track.xs[index]), self.across(edge, track.axis))
            distance = math.hypot(place[0] - x, place[1] - y)
            if distance <= reach and (best is None or distance <= best[0]):
                best = distance, self._hit("point", place, track, index)
            elif track.mark == "area" and best is None and track.stacked:
                a, b = sorted((self.across(track.lows[index], track.axis), self.across(track.highs[index], track.axis)))
                if a <= y <= b:
                    return self._hit("point", place, track, index)
        return best[1] if best else None

    def _hit(self, shape: str, geometry: tuple[float, ...], track: Track, index: int) -> Hit:
        value = track.values[index]

        def text() -> str:
            words = " ".join(self.text(price, track.axis) for price in value) if track.mark == "candle" else self.text(value, track.axis)
            return f"{track.name}, {self.chart.position_text(track, index)}: {words}"

        return Hit(shape, geometry, track.name, track.given(index), value, text)

    def hits(self) -> list[Hit]:
        """Every mark on screen."""
        return [self._hit("box" if shape == "candle" else shape, geometry, track, index) for shape, geometry, track, index in self.marks]

    def hits_of(self, spot: Spot) -> list[Hit]:
        """The marks a spot is about, in the order of the series: what the keyboard can click."""
        return [self._hit("point", self.place(Spot(spot.index, track.name)), track, spot.index) for track in self.tracks
                if (not spot.track or track.name == spot.track) and track.values[spot.index] is not None]


def _ribbon(high: list[Point], low: list[Point]) -> tuple[tuple[float, float, float], ...]:
    """Two edges joined at every place where one of them bends."""
    places = sorted({x for x, _y in high} | {x for x, _y in low})

    def heights(edge: list[Point]) -> Iterable[float]:
        at = 0
        for x in places:
            while at < len(edge) - 2 and edge[at + 1][0] < x:
                at += 1
            (x1, y1), (x2, y2) = edge[at], edge[at + 1]
            yield y1 if x2 <= x1 else y1 + (y2 - y1) * min(1.0, max(0.0, (x - x1) / (x2 - x1)))

    return tuple(zip(places, heights(high), heights(low)))


class Heat(Plane):
    """Cells coloured by their value: labels along the bottom, a series in each row, and a scale at the right."""

    def _measure(self, target: int) -> None:
        settings = self.chart.axes["y"]
        found = [part for track in self.tracks if (part := extent(track.values, *self.spread[track.name], track.whole))]
        low, high = min((low for low, _high in found), default=0.0), max((high for _low, high in found), default=1.0)
        low, high = settings.minimum if settings.minimum is not None else low, settings.maximum if settings.maximum is not None else high
        if low < 0 < high:
            low, high = -max(-low, high), max(-low, high)  # the neutral colour is zero
        if high <= low:
            high = low + (abs(low) * 0.1 or 1.0)
        ticks = ticks_inside(low, high, target)
        self.sides["left"] = Values(low, high, ticks, self._texts(ticks, settings.format, "left"), False)
        dark = self.sheet.dark
        stops = (COLD_DARK if dark else COLD_LIGHT) if low < 0 < high else HEAT_DARK if dark else HEAT_LIGHT
        self.ramp = [self._mix(stops, number / 255) for number in range(256)]

    def _mix(self, stops: Sequence[str], part: float) -> tuple[int, int, int]:
        at = min(len(stops) - 2, int(part * (len(stops) - 1)))
        rest = part * (len(stops) - 1) - at
        first, second = paint.rgb(self.sheet.widget, stops[at]), paint.rgb(self.sheet.widget, stops[at + 1])
        red, green, blue = (round(a + (b - a) * rest) for a, b in zip(first, second))
        return red, green, blue

    def heat(self, value: float) -> tuple[int, int, int]:
        return self.ramp[round(255 * min(1.0, max(0.0, self.sides["left"].part(value))))]

    def _right_room(self) -> int:
        sheet = self.sheet
        return sheet.px(12 + 14 + 8) + max((sheet.measure(text) for text in self.sides["left"].texts), default=0)

    def _side_labels(self, height: float, width: float) -> list[tuple[float, str]]:
        slot = height / max(1, len(self.tracks))
        step = max(1, math.ceil((self.sheet.line + 2) / slot))
        most = min(width * 0.38, self.sheet.px(220))
        return [(number, self.sheet.fit(track.name, most)) for number, track in enumerate(self.tracks) if number % step == 0]

    def _side_axis(self, labels: list[tuple[float, str]]) -> None:
        sheet, (left, top, right, base) = self.sheet, self.area
        slot = (base - top) / max(1, len(self.tracks))
        for number, text in labels:
            sheet.add("axis", Text(left - sheet.px(10), round(top + (number + 0.5) * slot), text, sheet.muted, "e"))
        bar, wide, high = round(right) + sheet.px(14), sheet.px(12), round(base - top)
        ramp = [self.ramp[round(255 * (1 - row / max(1, high - 1)))] for row in range(high)]
        sheet.add("axis", Picture(bar, round(top), wide, high, ("scale", wide, high, tuple(self.ramp[::51])),
                                  lambda: paint.png(wide, high, [bytes((*colour, 255)) * wide for colour in ramp]),
                                  lambda: [Block(bar, round(top) + row, bar + wide, min(round(base), round(top) + row + 8), "#{:02x}{:02x}{:02x}".format(*ramp[row]))
                                           for row in range(0, high, 8)], tag="scale"))
        side = self.sides["left"]
        for number in apart([(self.across(tick), sheet.line) for tick in side.ticks], 1):
            sheet.add("axis", Text(bar + wide + sheet.px(8), self.across(side.ticks[number]), side.texts[number], sheet.muted, "w"))

    def _cell(self, row: int, index: int) -> tuple[int, int, int, int]:
        left, top, right, base = self.area
        slot, gap = (base - top) / len(self.tracks), self.gap
        x0, x1 = self.along(self.tracks[0].xs[index] - 0.5), self.along(self.tracks[0].xs[index] + 0.5)
        return (round(max(left, x0)), round(top + row * slot), max(round(max(left, x0)) + 1, round(min(right, x1)) - gap),
                max(round(top + row * slot) + 1, round(top + (row + 1) * slot) - gap))

    def _draw_marks(self) -> None:
        sheet, (left, top, right, base) = self.sheet, self.area
        if not self.tracks:
            return
        first, last = self.spread[self.tracks[0].name]
        across, down = (right - left) / max(1, last - first), (base - top) / len(self.tracks)
        self.gap = sheet.px(2) if min(across, down) >= sheet.px(8) else 0
        if min(across, down) >= 4 and (last - first) * len(self.tracks) <= 2500:
            for row, track in enumerate(self.tracks):
                for index in range(first, last):
                    if track.values[index] is not None:
                        box = self._cell(row, index)
                        sheet.add("marks", Block(*box, "#{:02x}{:02x}{:02x}".format(*self.heat(track.values[index])), tag="cell"))
                        self.marks.append(("box", box, track, index))
            return
        x, y, wide, high = round(left), round(top), round(right - left), round(base - top)
        # More cells than there are pixels show their average; fewer are repeated.
        wide_parts, high_parts = min(wide, last - first), min(high, len(self.tracks))
        table = []
        for row in range(high_parts):
            rows = self.tracks[row * len(self.tracks) // high_parts:max(row * len(self.tracks) // high_parts + 1, (row + 1) * len(self.tracks) // high_parts)]
            line: list[tuple[int, int, int] | None] = []
            for column in range(wide_parts):
                begin, end = first + column * (last - first) // wide_parts, first + (column + 1) * (last - first) // wide_parts
                part = [value for track in rows for value in track.values[begin:max(end, begin + 1)] if value is not None]
                line.append(self.heat(sum(part) / len(part)) if part else None)
            table.append(line)
        cells_across, cells_down = [at * wide_parts // wide for at in range(wide)], [at * high_parts // high for at in range(high)]

        def quick() -> list[Block]:
            size = max(8, round(math.sqrt(wide * high / 800)))
            return [Block(x + a, y + d, min(x + wide, x + a + size), min(y + high, y + d + size), "#{:02x}{:02x}{:02x}".format(*colour), tag="cell")
                    for d in range(0, high, size) for a in range(0, wide, size) if (colour := table[cells_down[d]][cells_across[a]]) is not None]

        key = ("heat", wide, high, hash(tuple(tuple(line) for line in table)))
        sheet.add("marks", Picture(x, y, wide, high, key, lambda: cells_png(wide, high, cells_across, cells_down, table), quick, tag="cells"))

    def _references(self) -> None:
        pass  # the rows of a heat map are series: there is no value to put a line at

    def _bands(self) -> None:
        pass

    def find(self, x: float, y: float) -> Spot | None:
        if not self.inside(x, y) or not self.tracks:
            return None
        _left, top, _right, base = self.area
        track = self.tracks[min(len(self.tracks) - 1, int((y - top) / (base - top) * len(self.tracks)))]
        index = closest(track.xs, self.unit(x, y))
        return Spot(index, track.name) if index is not None and track.values[index] is not None else None

    def tip(self, spot: Spot) -> tuple[str, list[Row]]:
        label, values = self.values(spot)
        return label, [(colour, name, self.text(value)) for name, value, colour in values]

    def values(self, spot: Spot) -> tuple[str, list[tuple[str, Any, str]]]:
        track = self._track(spot.track)
        if track is None:
            return "", []
        value = track.values[spot.index]
        return self.chart.label_at(spot.index), [(track.name, value, "#{:02x}{:02x}{:02x}".format(*self.heat(value)))]

    def place(self, spot: Spot) -> Point:
        names = [track.name for track in self.tracks]
        if spot.track not in names:
            return self.area[:2]
        x0, y0, x1, y1 = self._cell(names.index(spot.track), spot.index)
        return (x0 + x1) / 2, (y0 + y1) / 2

    def step(self, spot: Spot | None, delta: int, turn: int = 0) -> Spot | None:
        """Along the row, or to the same label in another row."""
        if not self.tracks or not self.chart.count:
            return None
        names = [track.name for track in self.tracks]
        row = names.index(spot.track) if spot and spot.track in names else 0
        index = spot.index if spot else math.ceil(self.begin) - 1 if delta >= 0 else math.floor(self.end) + 1
        delta = delta if turn == 0 else 0
        row, index = row + turn, index + delta
        while 0 <= row < len(self.tracks) and max(0, self.begin) <= index <= min(self.end, self.chart.count - 1):
            if self.tracks[row].values[index] is not None:
                return Spot(index, names[row])
            row, index = row + turn, index + delta
        return spot

    def mark(self, spot: Spot) -> tuple[list[Any], list[Any]]:
        names = [track.name for track in self.tracks]
        if spot.track not in names:
            return [], []
        x0, y0, x1, y1 = self._cell(names.index(spot.track), spot.index)
        ink = self.sheet.colours["text"]
        sides = [Rule(x0, y0, x1, y0, ink, 2), Rule(x0, y1, x1, y1, ink, 2), Rule(x0, y0, x0, y1, ink, 2), Rule(x1, y0, x1, y1, ink, 2)]
        return [], sides

    def pick(self, x: float, y: float) -> Hit | None:
        spot = self.find(x, y)
        return self.hits_of(spot)[0] if spot else None

    def hits_of(self, spot: Spot) -> list[Hit]:
        track = self._track(spot.track)
        if track is None or track.values[spot.index] is None:
            return []
        return [self._hit("box", self._cell(self.tracks.index(track), spot.index), track, spot.index)]


__all__ = ["Heat", "Plane", "Spot", "Values"]
